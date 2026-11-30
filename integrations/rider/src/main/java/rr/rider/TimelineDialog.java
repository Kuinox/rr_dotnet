package rr.rider;

import com.google.gson.JsonObject;
import com.intellij.openapi.ui.DialogWrapper;
import com.intellij.ui.components.JBScrollPane;
import java.awt.*;
import java.util.ArrayDeque;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.function.Consumer;
import java.util.function.Supplier;
import javax.swing.*;
import javax.swing.table.DefaultTableModel;
import javax.swing.table.DefaultTableCellRenderer;
import org.jetbrains.annotations.NotNull;

/** Bounded pages of recorded source hits; never load the index into Rider. */
final class TimelineDialog extends DialogWrapper {
    private final TimelineAction.Stop stop;
    private final JTextField variable = new JTextField(14);
    private final JComboBox<Bucket> overview = new JComboBox<>();
    private final JButton apply = new JButton("Apply"), browse = new JButton("Browse range"),
            previous = new JButton("Previous"), next = new JButton("Next"), seek = new JButton("Seek to hit");
    private final JLabel status = new JLabel("Loading…");
    private final JTextArea values = new JTextArea(4, 60);
    private final DefaultTableModel model = new DefaultTableModel(new String[]{"Hit", "rr event", "Thread", "Method", "File", "Line"}, 0) {
        @Override public boolean isCellEditable(int row, int col) { return false; }
    };
    private final JTable table = new JTable(model);
    private final java.util.List<JsonObject> hits = new java.util.ArrayList<>();
    private final ArrayDeque<Long> back = new ArrayDeque<>();
    private String filter = "";
    private long after, current;
    private boolean more, busy, expired;
    private Timer timer;

    private record Bucket(long first, long last, long count, long firstHit) {
        @Override public String toString() { return first + "–" + last + " (" + count + " hits)"; }
    }
    TimelineDialog(TimelineAction.Stop stop) {
        super(stop.project(), false, IdeModalityType.MODELESS);
        this.stop = stop;
        setTitle("rr .NET — Indexed Timeline");
        setCancelButtonText("Close");
        // Source paths, method names and errors are untrusted recording data, not Swing HTML.
        var renderer = new DefaultTableCellRenderer();
        renderer.putClientProperty("html.disable", true);
        table.setDefaultRenderer(Object.class, renderer);
        status.putClientProperty("html.disable", true);
        table.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
        values.setEditable(false);
        table.getSelectionModel().addListSelectionListener(e -> {
            int i = table.getSelectedRow();
            if (i >= 0 && i < hits.size()) {
                var detail = new StringBuilder();
                hits.get(i).getAsJsonObject("values").entrySet().forEach(entry -> detail.append(entry.getKey())
                        .append(" = ").append(entry.getValue()).append('\n'));
                values.setText(detail.isEmpty() ? "No captured values" : detail.toString());
            } else values.setText("");
            values.setCaretPosition(0);
            buttons();
        });
        apply.addActionListener(e -> reload()); variable.addActionListener(e -> reload());
        browse.addActionListener(e -> { var b = (Bucket)overview.getSelectedItem(); if (b != null && b.count > 0) page(b.firstHit - 1, true, false); });
        overview.addActionListener(e -> buttons());
        next.addActionListener(e -> page(id(hits.getLast()), true, false));
        previous.addActionListener(e -> page(back.getFirst(), false, true));
        seek.addActionListener(e -> {
            long id = id(hits.get(table.getSelectedRow()));
            request(() -> stop.server().seek(Map.of("id", id)), result -> {
                if (result.get("currentId").getAsLong() != id) throw new IllegalStateException("Unexpected seek position");
                close(OK_EXIT_CODE);
            });
        });
        init();
        timer = new Timer(300, e -> { if (!stop.current()) expire(); });
        timer.start();
        reload();
    }
    private void buttons() {
        boolean ready = !busy && !expired;
        variable.setEnabled(ready); apply.setEnabled(ready); overview.setEnabled(ready);
        browse.setEnabled(ready && overview.getSelectedItem() instanceof Bucket b && b.count > 0);
        previous.setEnabled(ready && !back.isEmpty()); next.setEnabled(ready && more && !hits.isEmpty());
        seek.setEnabled(ready && table.getSelectedRow() >= 0);
    }
    private void expire() {
        expired = true; timer.stop(); buttons(); status.setText("This stop is no longer active. Close and reopen Timeline at the new stop.");
    }
    private Map<String,Object> args() {
        Map<String,Object> a = new HashMap<>(); if (!filter.isEmpty()) a.put("variable", filter); return a;
    }
    private void reload() {
        if (busy || expired) return;
        filter = variable.getText().trim(); back.clear(); more = false; clearRows(); overview.removeAllItems();
        var args = args(); args.put("buckets", 32);
        request(() -> stop.server().overview(args), result -> {
            for (var item : result.getAsJsonArray("buckets")) {
                var b = item.getAsJsonObject();
                overview.addItem(new Bucket(b.get("firstId").getAsLong(), b.get("lastId").getAsLong(), b.get("count").getAsLong(),
                        b.get("firstHitId").isJsonNull() ? 0 : b.get("firstHitId").getAsLong()));
            }
            page(0, false, false);
        });
    }
    private void clearRows() { table.clearSelection(); hits.clear(); model.setRowCount(0); values.setText(""); }
    private static long id(JsonObject hit) { return hit.get("id").getAsLong(); }
    private void page(long cursor, boolean remember, boolean pop) {
        var args = args(); args.put("after", cursor); args.put("limit", 50);
        request(() -> stop.server().timeline(args), result -> {
            var page = TimelinePage.read(result, cursor); current = page.currentId();
            clearRows(); int selected = -1;
            for (var hit : page.hits()) {
                hits.add(hit);
                model.addRow(new Object[]{id(hit), hit.get("event").isJsonNull() ? "—" : hit.get("event").getAsLong(),
                    hit.get("thread").getAsInt(), hit.get("method").getAsString(), hit.get("file").getAsString(), hit.get("line").getAsInt()});
                if (id(hit) == current) selected = hits.size() - 1;
            }
            if (selected >= 0) table.setRowSelectionInterval(selected, selected);
            if (remember) back.push(after); if (pop) back.pop(); after = cursor;
            more = page.hasMore();
            status.setText("Current hit: " + current + (hits.isEmpty() ? "   •   No matching hits" : "   •   Showing " + id(hits.getFirst()) + "–" + id(hits.getLast())));
        });
    }
    private void request(Supplier<CompletableFuture<JsonObject>> send, Consumer<JsonObject> display) {
        if (busy || expired || isDisposed()) return;
        if (!stop.current()) { expire(); return; }
        busy = true; buttons(); status.setText("Loading…");
        try {
            send.get().whenComplete((body, error) -> SwingUtilities.invokeLater(() -> {
                if (isDisposed() || expired) return;
                if (!stop.current()) { expire(); return; }
                busy = false;
                try { if (error != null) status.setText("Request failed: " + error.getMessage()); else display.accept(body); }
                catch (RuntimeException ex) { status.setText("Invalid timeline response: " + ex.getMessage()); }
                if (!isDisposed()) buttons();
            }));
        } catch (RuntimeException ex) { busy = false; buttons(); status.setText("Request failed: " + ex.getMessage()); }
    }
    @Override protected JComponent createCenterPanel() {
        var panel = new JPanel(new BorderLayout(4,4)); var top = new JPanel(new FlowLayout(FlowLayout.LEFT));
        top.add(new JLabel("Variable (exact):")); top.add(variable); top.add(apply); top.add(overview); top.add(browse); panel.add(top, BorderLayout.NORTH);
        var split = new JSplitPane(JSplitPane.VERTICAL_SPLIT, new JBScrollPane(table), new JBScrollPane(values));
        split.setResizeWeight(.78); split.setPreferredSize(new Dimension(800, 370)); panel.add(split, BorderLayout.CENTER);
        var footer = new JPanel(new BorderLayout()); var nav = new JPanel(new FlowLayout(FlowLayout.LEFT));
        nav.add(previous); nav.add(next); nav.add(seek); footer.add(nav, BorderLayout.WEST); footer.add(status, BorderLayout.SOUTH); panel.add(footer, BorderLayout.SOUTH);
        return panel;
    }
    @Override protected Action @NotNull [] createActions() { return new Action[]{getCancelAction()}; }
    @Override protected void dispose() { if (timer != null) timer.stop(); super.dispose(); }
}
