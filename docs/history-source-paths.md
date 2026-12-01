# Open recorded source from a different checkout

An indexed history stores the source paths from the recording build. To use a copy of the same revision on another machine, set `sourceFileMap` on the DAP `launch` or `attach` request. For example, a Windows editor can open a history recorded in WSL:

```json
{
  "type": "rr-dotnet",
  "request": "launch",
  "name": "Recorded service",
  "history": "D:\\captures\\service.sqlite",
  "sourceFileMap": {
    "/home/dev/service": "C:\\work\\service",
    "/home/dev/service/generated": "D:\\symbols\\generated"
  }
}
```

The keys are **recorded** directories; the values are **editor-local** directories. Use the original spelling of the recorded path. The adapter matches whole path components and chooses the longest prefix. `/src/app` does not match `/src/apple`. Windows drive and UNC prefixes can match without regard to case; the suffix is not case-converted. Unmatched paths are unchanged. Use distinct local directories so the reverse mapping is unambiguous. No file is copied or read by the adapter; the editor must have the matching sources.

Stack frames, breakpoint responses, and logpoint output use editor-local paths. Set a breakpoint in the local file: the adapter translates the path back before checking the recording. The custom `rr/timeline`, `rr/overview` and [`rr/series`](history-series.md) `file` filters **always take the exact recorded path**, as returned in timeline rows. Their breakpoint-only overview uses the mapped, verified breakpoints automatically.
