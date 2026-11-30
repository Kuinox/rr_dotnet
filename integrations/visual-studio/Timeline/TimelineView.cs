using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Data;
using System.Windows.Media;
using Newtonsoft.Json.Linq;
using Microsoft.VisualStudio.Shell;

namespace RrDotNet.VisualStudio
{
    internal sealed class TimelineView : UserControl, IDisposable
    {
        private readonly TextBox file = new TextBox(), line = new TextBox(), variable = new TextBox();
        private readonly CheckBox breaks = new CheckBox { Content = "Breakpoint hits only", ToolTip = "Restrict the overview to debugger breakpoint hits; apply filters to update." };
        private readonly UniformGrid chart = new UniformGrid { Rows = 1, Height = 48 };
        private readonly TextBlock status = new TextBlock { TextWrapping = TextWrapping.Wrap };
        private readonly TextBox details = new TextBox { IsReadOnly = true, Height = 80, VerticalScrollBarVisibility = ScrollBarVisibility.Auto, HorizontalScrollBarVisibility = ScrollBarVisibility.Auto };
        private readonly DataGrid rows = new DataGrid { AutoGenerateColumns = false, IsReadOnly = true, CanUserSortColumns = false, SelectionMode = DataGridSelectionMode.Single };
        private readonly Button previous, next, seek;
        private readonly Stack<long> back = new Stack<long>();
        private TimelineClient client;
        private JObject filters = new JObject();
        private bool busy, dirty, closed, restricted, hasMore;
        private long after, last;

        public TimelineView()
        {
            var dock = new DockPanel { Margin = new Thickness(6) };
            var top = new StackPanel(); DockPanel.SetDock(top, Dock.Top); dock.Children.Add(top);
            var toolbar = new WrapPanel(); top.Children.Add(toolbar);
            ActionButton(toolbar, "Connect to indexed debugger", ConnectAsync);
            ActionButton(toolbar, "Refresh", RefreshAsync);
            Field(toolbar, "File", file, 160); Field(toolbar, "Line", line, 48); Field(toolbar, "Variable", variable, 96);
            toolbar.Children.Add(breaks);
            ActionButton(toolbar, "Apply filters", ApplyAsync);
            top.Children.Add(new TextBlock { Text = "Full history · select a bar to browse matching hits (does not seek)" });
            top.Children.Add(chart);
            var nav = new WrapPanel(); top.Children.Add(nav);
            previous = ActionButton(nav, "Previous", async () => { var cursor = back.Peek(); await PageAsync(cursor); back.Pop(); });
            next = ActionButton(nav, "Next", async () => { var old = after; await PageAsync(last); back.Push(old); });
            seek = ActionButton(nav, "Seek selected hit", SeekAsync);
            top.Children.Add(status);
            var bottom = new StackPanel(); DockPanel.SetDock(bottom, Dock.Bottom); dock.Children.Add(bottom);
            bottom.Children.Add(new TextBlock { Text = "Captured variables at selected hit" }); bottom.Children.Add(details);
            foreach (var key in new[] { "id", "event", "file", "line", "method", "thread" })
                rows.Columns.Add(new DataGridTextColumn { Header = key == "id" ? "Hit" : key, Binding = new Binding("[" + key + "]") });
            rows.SelectionChanged += (_, __) => { details.Text = (rows.SelectedItem as JObject)?["values"]?.ToString() ?? ""; Controls(); };
            dock.Children.Add(rows); Content = dock; Controls();
            status.Text = "Start a local or SSH indexed debug session, then connect.";
        }

        private static void Field(Panel panel, string label, TextBox box, int width)
        {
            panel.Children.Add(new Label { Content = label, Target = box }); box.Width = width; panel.Children.Add(box);
        }

        private Button ActionButton(Panel panel, string text, Func<Task> action)
        {
            var b = new Button { Content = text, Margin = new Thickness(2), Padding = new Thickness(4, 1, 4, 1) };
            b.Click += (_, __) => RunAsync(action).FileAndForget("rr-dotnet/TimelineAction"); panel.Children.Add(b); return b;
        }

        private async Task RunAsync(Func<Task> action)
        {
            if (busy || closed) return;
            busy = true; IsEnabled = false;
            try
            {
                await action();
                while (dirty && !closed) { dirty = false; await RefreshAsync(); }
            }
            catch (Exception e) { status.Text = e.Message; }
            finally { busy = false; IsEnabled = !closed; Controls(); }
        }

        private void Controls()
        {
            previous.IsEnabled = back.Count > 0; next.IsEnabled = hasMore; seek.IsEnabled = rows.SelectedItem is JObject && client != null;
        }

        private async Task ConnectAsync()
        {
            var connected = TimelineClient.Connect(); Detach(); client = connected;
            client.Changed += Changed;
            after = 0; back.Clear(); rows.ItemsSource = null; hasMore = false; chart.Children.Clear();
            await RefreshAsync();
        }

        private void Changed(object sender, EventArgs e)
        {
            _ = Dispatcher.BeginInvoke(new Action(() =>
            {
                if (closed || client == null) return;
                if (busy) dirty = true; else RunAsync(RefreshAsync).FileAndForget("rr-dotnet/TimelineRefresh");
            }));
        }

        private async Task ApplyAsync()
        {
            RequireClient();
            var args = new JObject();
            if (file.Text.Length != 0) args["file"] = file.Text;
            if (variable.Text.Length != 0) args["variable"] = variable.Text;
            if (line.Text.Length != 0)
            {
                if (!int.TryParse(line.Text, out var n) || n < 1) throw new ArgumentException("Line must be a positive integer.");
                args["line"] = n;
            }
            filters = args; restricted = breaks.IsChecked == true; after = 0; back.Clear();
            rows.ItemsSource = null; hasMore = false; chart.Children.Clear(); await RefreshAsync();
        }

        private TimelineClient RequireClient() => client ?? throw new InvalidOperationException("Connect to an indexed session first.");

        private async Task RefreshAsync()
        {
            var args = (JObject)filters.DeepClone(); args["buckets"] = 64; args["breakpoints"] = restricted;
            var overview = await RequireClient().RequestAsync("rr/overview", args);
            if (closed) return;
            Chart(overview); await PageAsync(after);
        }

        private void Chart(JObject overview)
        {
            chart.Children.Clear();
            var buckets = (JArray)overview["buckets"];
            long max = Math.Max(1, buckets.Max(b => (long)b["count"]));
            long position = (long)overview["currentId"];
            foreach (var b in buckets)
            {
                long count = (long)b["count"], lo = (long)b["firstId"], hi = (long)b["lastId"];
                var bar = new Border { Height = count == 0 ? 1 : 2 + 44.0 * count / max, Background = lo <= position && position <= hi ? Brushes.DarkOrange : Brushes.SteelBlue, VerticalAlignment = VerticalAlignment.Bottom };
                var button = new Button { Content = bar, HorizontalContentAlignment = HorizontalAlignment.Stretch, VerticalContentAlignment = VerticalAlignment.Bottom, Padding = new Thickness(0), BorderThickness = new Thickness(0.5), ToolTip = $"Hits {lo}–{hi}: {count} matches" };
                if (count != 0)
                {
                    long cursor = (long)b["firstHitId"] - 1;
                    button.Click += (_, __) => RunAsync(async () => { var old = after; await PageAsync(cursor); if (old != after) back.Push(old); }).FileAndForget("rr-dotnet/TimelineBrowse");
                }
                else button.IsEnabled = false;
                chart.Children.Add(button);
            }
        }

        private async Task PageAsync(long cursor)
        {
            var args = (JObject)filters.DeepClone(); args["after"] = cursor; args["limit"] = 100;
            var page = await RequireClient().RequestAsync("rr/timeline", args);
            if (closed) return;
            long? selected = (long?)(rows.SelectedItem as JObject)?["id"];
            var hits = ((JArray)page["hits"]).Children<JObject>().ToArray();
            rows.ItemsSource = hits;
            rows.SelectedItem = hits.FirstOrDefault(x => (long)x["id"] == selected) ?? hits.FirstOrDefault();
            after = cursor; hasMore = (bool)page["hasMore"]; last = hits.Length == 0 ? cursor : (long)hits.Last()["id"];
            status.Text = $"Debugger at hit {page["currentId"]} · " + (hits.Length == 0 ? "No matching hits" : $"Showing {hits.Length} hits ({hits[0]["id"]}–{last})");
        }

        private async Task SeekAsync()
        {
            if (!(rows.SelectedItem is JObject hit)) return;
            await RequireClient().RequestAsync("rr/seek", new JObject { ["id"] = hit["id"] });
            await RefreshAsync();
        }

        private void Detach()
        {
            if (client == null) return;
            client.Changed -= Changed; client.Dispose(); client = null;
        }

        public void Dispose() { closed = true; Detach(); }
    }
}
