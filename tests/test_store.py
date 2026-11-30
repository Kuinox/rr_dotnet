import contextlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'cli'))
from rrhistory.store import connect, build_index, markers
from rrhistory.report import export


class StoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name); self.log=self.root/'hits'; self.db=self.root/'history.sqlite'
        self.record = dict(file='stacks/Flow.cs',line=42,method='Tick',thread=7,osThread=902,values={'x':'</script>🔥'})
        self.raw = (json.dumps(self.record,ensure_ascii=False)+'\n').encode()
        self.log.write_bytes(self.raw*2)

    def dump(self, descriptor, size, pos):
        return [b'{\n', f"  real_time:1.1 global_time:{pos}, event:`SYSCALL: write' (state:EXITING_SYSCALL) tid:902, ticks:123\n".encode(),
                f'rax:0x{size:x} rdi:0x{descriptor:x} rdx:0x{size:x} rsi:0x0\n'.encode(),b'}\n']

    def test_correlated_markers_and_readonly(self):
        lines=self.dump(10,900,9)+self.dump(198,len(self.raw),100)+self.dump(198,len(self.raw),103)
        self.assertEqual(build_index(self.log,self.db,markers(iter(lines))),2)
        with contextlib.closing(connect(self.db)) as db:
            self.assertEqual([r[0] for r in db.execute('select event from hits order by id')],[100,103])
            with self.assertRaises(sqlite3.OperationalError): db.execute('drop table hits')

    def test_compat_task_is_not_a_history_marker(self):
        compat=self.dump(1,3,1)
        compat[2]=b'eax:0x3 ebx:0x1 ecx:0x11000 edx:0x3 edi:0xc6\n'
        self.assertEqual(list(markers(iter(compat+self.dump(198,32,7)))),[(7,902,32)])
        compat[2]=compat[2].replace(b'ebx:0x1 ',b'ebx:0xc6 ')
        with self.assertRaisesRegex(ValueError,'i386 write'):
            list(markers(iter(compat)))

    def test_reject_mismatches_keep_old_index(self):
        self.db.write_bytes(b'KEEP'); valid=(100,902,len(self.raw)); v2=(110,902,len(self.raw))
        for events in [[valid],[valid,v2,v2],[valid,valid],[valid,(110,903,len(self.raw))],[valid,(110,902,len(self.raw)-1)]]:
            with self.subTest(events=events), self.assertRaises(ValueError): build_index(self.log,self.db,iter(events))
            self.assertEqual(self.db.read_bytes(),b'KEEP')
        self.assertEqual(list(self.root.glob('.index-*')),[])

    def test_truncated_capture_and_report(self):
        self.log.write_bytes(self.raw[:-1]);
        with self.assertRaises(ValueError): build_index(self.log,self.db)
        self.log.write_bytes(self.raw); build_index(self.log,self.db)
        report=self.root/'slice.html'; export(self.db,report)
        self.assertIn(r'\u003c/script>',report.read_text()); self.assertNotIn('"x":"</script>',report.read_text())
        with self.assertRaises(FileExistsError): export(self.db,self.db)
