using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using Json = System.Collections.Generic.Dictionary<string, object>;

internal partial class Launcher {
    private bool measuring, polling;
    private Json totals, settings;
    private string focusStorage, focusSession;
    private string filterSpace = "All";
    private List<Row> spaceRows = new List<Row>();
    private readonly Dictionary<string, string> categories = new Dictionary<string, string> {
        { "content", "创作内容" }, { "git", "Git 历史" }, { "build", "构建缓存" }, { "play", "试玩展开目录" },
        { "zip", "导出 ZIP" }, { "reports", "报告与证据" }, { "sdk", "SDK" }, { "installation", "工作包" },
        { "materials", "创作资料" }, { "userdata", "个人数据" }, { "metadata", "清单与入口" }, { "other", "待确认" }
    };
    private readonly Dictionary<string, string> states = new Dictionary<string, string> {
        { "waiting", "等待首连" }, { "running", "运行中" }, { "grace", "等待重连" }, { "stopping", "正在停止" },
        { "exited", "已退出" }, { "stale", "仅余旧登记" }, { "unknown", "状态未知" }
    };

    private void WireViews() {
        foreach (var kind in new[] { "All", "Game", "Install", "Other" }) {
            string choice = kind;
            Btn(kind + "Space").Click += delegate { FilterSpace(choice, null); };
        }
        Btn("Measure").Click += delegate { Measure(); };
        List("Owners").SelectionChanged += delegate { Breakdown(); };
        Btn("Diagnose").Click += delegate { Diagnose(); };
        Btn("PickLibrary").Click += delegate { Choose("DefaultParent"); };
        Btn("UseLibrary").Click += async delegate { await Work(SaveLibrary, "正在检查新位置…"); };
        Btn("Installs").Click += delegate { focusStorage = App.Home; filterSpace = "Install"; Go("Space"); };
        Btn("GoPlay").Click += delegate { Go("Library"); };
        Btn("Play").Click += async delegate { await Work(Play, "正在校验发布文件并启动本机试玩…"); };
        Find<ComboBox>("Sites").SelectionChanged += delegate {
            Btn("Play").IsEnabled = Find<ComboBox>("Sites").SelectedItem != null && !busy;
        };
        List("Instances").SelectionChanged += delegate { SessionDetails(); };
        timer.Interval = TimeSpan.FromSeconds(2);
        timer.Tick += delegate { if (!busy) Poll(); };
        Btn("Poll").Click += delegate { Poll(); };
        Btn("Visit").Click += async delegate { await Work(Revisit, "正在确认会话…"); };
        Btn("Stop").Click += delegate { ControlSession(false); };
        Btn("Transfer").Click += delegate { ControlSession(true); };
        List("Projects").SelectionChanged += delegate { Find<CheckBox>("Persist").IsChecked = false; };
    }

    private TextBlock Line(StackPanel parent, string text, int size = 13, string tint = "Dim", int top = 6) {
        var line = new TextBlock { Text = text, FontSize = size, TextWrapping = TextWrapping.Wrap,
            Foreground = tint == "" ? Brushes.WhiteSmoke : (Brush)window.Resources[tint],
            Margin = new Thickness(0, top, 0, 0) };
        if (size >= 15) line.FontWeight = FontWeights.SemiBold;
        parent.Children.Add(line);
        return line;
    }
    private static long Count(Json data, string key) {
        long value; return Int64.TryParse(Get(data, key), out value) ? value : 0;
    }
    private static string Size(long size) {
        var suffix = new[] { "B", "KiB", "MiB", "GiB", "TiB" };
        double amount = size;
        int i = 0;
        while (amount >= 1024 && i < suffix.Length - 1) { amount /= 1024; i++; }
        return amount.ToString(i == 0 ? "N0" : "0.##") + " " + suffix[i];
    }
    private static string Summary(Json row) {
        return Count(row, "files").ToString("N0") + " 个文件   ·   " + Size(Count(row, "bytes"));
    }
    private void FilterSpace(string filter, string select) {
        filterSpace = filter;
        foreach (var key in new[] { "All", "Game", "Install", "Other" }) Active(key + "Space", key == filter);
        var rows = spaceRows.Where(r => filter == "All" || Get(r.Data, "group") == filter).ToList();
        SelectRows("Owners", rows, r => Same(r.Folder, select));
        Breakdown();
    }
    private async void Measure() {
        if (measuring) return;
        measuring = true;
        var previous = List("Owners").SelectedItem as Row;
        string select = focusStorage ?? (previous == null ? SelectedPath() : previous.Folder);
        focusStorage = null;
        Btn("Measure").IsEnabled = false;
        Find<ProgressBar>("Busy").IsIndeterminate = true;
        Note("正在核对磁盘文件和清单，可以继续使用工程库。");
        Label("Total").Text = "统计中…";
        try {
            var data = await Query("hub", "space");
            if (closed) return;
            totals = data;
            Label("Total").Text = Summary(data) + "     ·     " + Get(data, "elapsedMs") + " ms" +
                                 (Yes(data, "complete") ? "     ·     只读" : "     ·     部分目录未计入");
            Label("Total").ToolTip = Count(data, "bytes").ToString("N0") + " 字节";
            Label("Scope").Text = "范围    " + Get(data, "root") + "    ·    普通文件长度之和，排除目录与链接不计入";
            Label("Scope").ToolTip = Label("Scope").Text;
            var rows = new List<Row> { new Row(data, "整个工作区", "按来源归属，文件仅计一次", Size(Count(data, "bytes")), "Σ") };
            int alerts = Rows(data, "issues").Count();
            if (alerts > 0) rows.Add(new Row(new Json { { "issues", data["issues"] }, { "group", "Other" } }, "待核对", "查看原因和保留建议", alerts + " 项", "!"));
            foreach (string kind in new[] { "games", "installs", "materials", "others" }) {
                foreach (var item in Rows(data, kind)) {
                    item["group"] = kind == "games" ? "Game" : kind == "installs" ? "Install" : "Other";
                    string icon = kind == "installs" ? "装" : kind == "materials" ? "资" : kind == "others" ? "?" : "";
                    string name = Get(item, "title");
                    if (kind == "installs") name = (Yes(item, "current") ? "当前   " : "工作包   ") +
                        "v" + Get(item, "version", "未知") + "  " + Short(Get(item, "commit"));
                    rows.Add(new Row(item, name, Get(item, "path"), Size(Count(item, "bytes")), icon));
                }
            }
            spaceRows = rows;
            FilterSpace(filterSpace, select);
            if (page == "Space") Note("工作区按归属去重。可重建量为估算上限，现有文件全部保留。");
        } catch (Exception ex) {
            totals = null;
            spaceRows.Clear();
            List("Owners").ItemsSource = null;
            Label("Total").Text = "统计未完成，请检查工作区路径后重试。";
            Label("Scope").Text = "";
            if (page == "Space") Error(ex);
        } finally {
            measuring = false;
            Find<ProgressBar>("Busy").IsIndeterminate = busy;
            Btn("Measure").IsEnabled = true;
        }
    }
    private void Breakdown() {
        var panel = Find<StackPanel>("Breakdown");
        panel.Children.Clear();
        var row = List("Owners").SelectedItem as Row;
        Find<ScrollViewer>("DetailScroll").ScrollToTop();
        if (row == null) {
            if (totals != null) Line(panel, "所选范围内暂无此类记录。", 14);
            return;
        }
        var data = row.Data;
        Line(panel, row.Title, 17, "", 0);
        if (Child(data, "categories") == null) {
            foreach (var issue in Rows(data, "issues")) {
                Line(panel, Get(issue, "message"), 13, "Gold", 15);
                Line(panel, Get(issue, "path"), 12);
            }
            return;
        }
        Line(panel, Summary(data) + "    ·    " + Count(data, "bytes").ToString("N0") + " 字节", 13, "Mint");
        if (row.Folder.Length > 0) Line(panel, row.Folder, 12);
        if (Child(data, "physical") != null) {
            Line(panel, "安装目录文件合计   " + Summary(Child(data, "physical")) + "。匹配的缓存已计入对应工程，勿重复相加。", 12);
            Line(panel, "Emscripten " + Get(data, "emsdk", "未知") + "    ·    Python " + Get(data, "python", "未知"), 12);
        }
        if (data.ContainsKey("copy")) Line(panel, "副本 " + Get(data, "copy") + "   ·   包含在其他位置找到的匹配缓存", 12);
        var buckets = Child(data, "categories");
        foreach (string key in categories.Keys.Concat(buckets.Keys.Except(categories.Keys))) {
            var bucket = Child(buckets, key);
            if (bucket == null) continue;
            bool missing = !Yes(bucket, "measured");
            var grid = new Grid { Margin = new Thickness(0, 13, 0, 0) };
            grid.ColumnDefinitions.Add(new ColumnDefinition());
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            var name = new TextBlock { Text = categories.ContainsKey(key) ? categories[key] : key, FontSize = 13, FontWeight = FontWeights.SemiBold };
            var amount = new TextBlock { Text = missing ? "范围内未发现" : Summary(bucket), FontSize = 12,
                Foreground = (Brush)window.Resources[missing ? "Dim" : "Mint"], VerticalAlignment = VerticalAlignment.Center };
            Grid.SetColumn(amount, 1);
            grid.Children.Add(name); grid.Children.Add(amount); panel.Children.Add(grid);
            grid.ToolTip = Get(bucket, "reason") + "\n" + Count(bucket, "bytes").ToString("N0") + " 字节";
            if (!missing) {
                panel.Children.Add(new ProgressBar { Minimum = 0, Maximum = Math.Max(1, Count(data, "bytes")),
                    Value = Count(bucket, "bytes"), Margin = new Thickness(0, 5, 0, 0), Height = 3, BorderThickness = new Thickness(),
                    Foreground = (Brush)window.Resources[Yes(bucket, "rebuildable") ? "Gold" : "Mint"],
                    Background = new SolidColorBrush(Color.FromRgb(49, 65, 76)) });
                Line(panel, Get(bucket, "reason"), 12, "Dim", 4);
            }
        }
        Line(panel, "可重建估计上限   " + Size(Count(data, "estimatedBytes")) + "    ·    本次可回收 0 B", 13, "Gold", 18);
        Line(panel, "保留安装、个人数据、历史交付与在用状态未确认的文件。这里只做统计。", 12);
    }

    private async void Diagnose() {
        Btn("Diagnose").IsEnabled = false;
        Btn("UseLibrary").IsEnabled = false;
        var panel = Find<StackPanel>("EnvironmentInfo");
        try {
            settings = await Query("hub", "settings");
            Field("DefaultParent").Text = Get(settings, "library");
            panel.Children.Clear();
            Line(panel, "当前工作包   v" + Get(settings, "version") + "   " + Short(Get(settings, "revision")), 16, "", 1);
            Line(panel, Get(settings, "home"), 12);
            Line(panel, "工作区", 15, "", 14);
            Line(panel, Get(settings, "root"), 13, "Mint");
            Line(panel, "本机范围设置    " + Get(settings, "config"), 12);
            Line(panel, "开发工具", 15, "", 16);
            Line(panel, "Python " + Get(settings, "python") + "   ·   Emscripten " + Get(settings, "emsdk", "未发现"), 13, "Mint");
            var tools = Child(settings, "tools");
            foreach (string name in new[] { "cmake", "ninja", "web" })
                if (Get(tools, name).Length > 0) Line(panel, name + "    " + Get(tools, name), 12);
            if (Get(tools, "error").Length > 0) Line(panel, Get(tools, "error"), 13, "Gold");
            Line(panel, "构建 Windows 游戏还需要 Visual Studio C++ 桌面开发工具和 Windows SDK。", 12);
            if (page == "Setup") Note("这里只检查工具位置。实际构建可验证其可用性。");
            Btn("UseLibrary").IsEnabled = true;
        } catch (Exception ex) { if (page == "Setup") Error(ex); }
        finally { Btn("Diagnose").IsEnabled = true; }
    }
    private async Task SaveLibrary() {
        string path = Field("DefaultParent").Text;
        CheckAbsolute(path);
        await Query("hub", "set-library", path, "--revision", Get(settings, "settingsRevision"));
        Field("Parent").Clear();
        await Refresh(null);
        Diagnose();
        Note("已保存新建工程的默认位置。");
    }


    private static bool Live(Json row) {
        string state = Get(row, "state");
        return state == "waiting" || state == "running" || state == "grace";
    }
    private string Status(Json record) {
        string state = Get(record, "state");
        string label = states.ContainsKey(state) ? states[state] : "状态未知";
        if ((state == "grace" || state == "waiting") && Get(record, "remainingSeconds").Length > 0)
            return label + " " + Get(record, "remainingSeconds") + " s";
        if (state == "running") return label + " · " + Get(record, "tabs") + " 页";
        return label;
    }
    private Json Session() {
        var row = List("Instances").SelectedItem as Row;
        return row == null ? null : row.Data;
    }
    private async void Poll() {
        if (polling || closed) return;
        polling = true;
        Btn("Poll").IsEnabled = false;
        try {
            var data = await Query("session", "list");
            if (page != "Run" || closed) return;
            var rows = Rows(data, "sessions").OrderByDescending(item => Live(item))
                .ThenByDescending(item => Get(item, "startedAt"))
                .Select(item => new Row(item, Get(item, "title", "未知会话"),
                    Get(item, "owner", "未知") + "   ·   " + Get(item, "url", Short(Get(item, "id"))), Status(item), Live(item) ? "▶" : "■")).ToList();
            int count = rows.Count(r => Live(r.Data));
            timer.Interval = TimeSpan.FromSeconds(count > 0 ? 1.5 : 6);
            string id = focusSession ?? Get(Session(), "id");
            focusSession = null;
            SelectRows("Instances", rows, r => Get(r.Data, "id") == id);
            Show("NoSessions", rows.Count == 0);
            Show("SessionPanel", rows.Count > 0);
            Label("RunSummary").Text = "本安装   ·   " + count + " 个活动会话   ·   " + rows.Count +
                " 条记录     关闭最后一页后可短暂重连。常驻服务需手动停止。";
            SessionDetails();
        } catch (Exception ex) {
            if (page == "Run") {
                List("Instances").ItemsSource = null;
                Label("RunSummary").Text = "无法核对会话。请刷新后重试。";
                Error(ex);
            }
        } finally { polling = false; Btn("Poll").IsEnabled = true; }
    }
    private void SessionDetails() {
        var current = Session();
        var panel = Find<StackPanel>("SessionInfo");
        panel.Children.Clear();
        bool active = Live(current);
        bool controlled = active && Get(current, "owner") == "hub";
        Btn("Stop").IsEnabled = controlled && !busy;
        Btn("Visit").IsEnabled = controlled && !busy;
        Find<StackPanel>("Release").IsEnabled = controlled && !busy;
        Show("Release", controlled);
        if (Field("Address").Text != Get(current, "url")) Field("Address").Text = Get(current, "url");
        if (current == null) return;
        string mode = Get(current, "mode");
        string usage = mode == "persistent" ? "常驻" : mode == "test" ? "限时测试" : "随页面结束";
        Line(panel, Get(current, "title", "未知会话"), 17, "", 1);
        Line(panel, Status(current) + "    ·    " + usage, 14, active ? "Mint" : "Gold");
        Line(panel, "负责人   " + Get(current, "owner", "未知") + "    ·    修订 " + Get(current, "revision", "—"));
        Line(panel, "实例 " + Get(current, "id"), 12);
        Line(panel, "副本 " + Get(current, "copy", "—") + "   ·   PID " + Get(current, "pid", "—"), 12);
        Line(panel, "玩家 v" + Get(current, "version", "—") + "   ·   内容 " + Short(Get(current, "identity")) +
            "   ·   工作包 " + Short(Get(current, "engineRevision")), 12);
        Line(panel, Get(current, "site", Get(current, "path")), 12);
        DateTimeOffset started;
        if (DateTimeOffset.TryParse(Get(current, "startedAt"), out started))
            Line(panel, "启动于  " + started.LocalDateTime.ToString("yyyy-MM-dd HH:mm:ss"), 12);
        if (active && !controlled) Line(panel, "由其他任务控制。可请负责人通过 CLI 移交给 hub。", 12, "Gold");
        if (!active && Get(current, "reason").Length > 0) {
            string reason = Get(current, "reason");
            var reasons = new Dictionary<string, string> {
                { "last_page", "最后一页已关闭" }, { "no_page", "未等到首个页面连接" }, { "timeout", "测试到时" },
                { "cancelled", "已取消" }, { "stopped", "负责人已停止服务" }, { "process_changed", "进程已结束或身份已改变" },
                { "invalid_record", "无法核对登记文件" }, { "unconfirmed", "目前无法确认服务身份，请保留现场后刷新" }
            };
            Line(panel, "记录    " + (reasons.ContainsKey(reason) ? reasons[reason] : reason), 12);
        }
    }
    private async Task Play() {
        var project = List("Projects").SelectedItem as Row;
        var site = Find<ComboBox>("Sites").SelectedItem as ComboBoxItem;
        if (project == null || site == null) throw new Exception("请先选择一个有效的网页试玩包。");
        var mode = Find<CheckBox>("Persist").IsChecked == true ? "persistent" : "play";
        var data = await Query("session", "start", project.Folder, "--site", site.Tag.ToString(),
                               "--mode", mode, "--owner", "hub", "--no-open");
        var record = Child(data, "session");
        focusSession = Get(record, "id");
        if (closed) return;
        Go("Run");
        try { Visit(Get(record, "url")); }
        catch (Exception) {
            throw new Exception("无法启动浏览器。请复制会话地址打开，或停止这项服务。");
        }
    }
    private async Task Revisit() {
        var old = Session();
        if (!Live(old)) return;
        var data = await Query("session", "list", "--id", Get(old, "id"));
        var current = Rows(data, "sessions").FirstOrDefault();
        if (!Live(current) || !Same(Get(old, "url"), Get(current, "url")) ||
            Get(current, "owner") != "hub" || Get(old, "revision") != Get(current, "revision"))
            throw new Exception("此服务已不可用。请从工程库重新启动。");
        Visit(Get(current, "url"));
        Note("已请求浏览器打开同一会话。");
    }
    private async void ControlSession(bool transfer) {
        var old = Session();
        if (!Live(old) || Get(old, "owner") != "hub") return;
        string to = Field("Owner").Text.Trim();
        if (transfer && (to.Length == 0 || to == "hub")) { Note("请填写不同于 hub 的接手任务名。", true); return; }
        string prompt = transfer ? "将这项会话的控制权移交给 " + to + "？" : "停止这项服务？现有页面将无法重新连接。";
        if (MessageBox.Show(window, prompt + "\n" + Get(old, "title") + "   " + Get(old, "url"),
            "若境中心", MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) != MessageBoxResult.Yes) return;
        await Work(async () => {
            var command = new List<string> { "session", transfer ? "transfer" : "stop", Get(old, "id"),
                                           "--owner", "hub", "--revision", Get(old, "revision") };
            if (transfer) { command.Add("--to"); command.Add(to); }
            await Query(command.ToArray());
            focusSession = Get(old, "id");
            Field("Owner").Clear();
            Note(transfer ? "已移交控制权。" : "本机服务已停止。");
            Poll();
        }, transfer ? "正在核对控制权并移交…" : "正在等待本机服务正常退出…");
    }
}
