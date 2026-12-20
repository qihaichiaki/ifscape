using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using Json = System.Collections.Generic.Dictionary<string, object>;

internal partial class Launcher {
    private enum RunView { Web, Windows, Budget }
    private RunView runs;
    private bool measuring, polling, readingLive, readingBudget, showingProof, refreshingRuns;
    private Json totals, settings;
    private string focusStorage, focusSession, selectedSession;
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
        WireExport();
        foreach (var kind in new[] { "All", "Game", "Install", "Other" }) {
            string choice = kind;
            Btn(kind + "Space").Click += delegate { FilterSpace(choice, null); };
        }
        Btn("Measure").Click += delegate { Measure(); };
        Btn("Proof").Click += delegate { showingProof = !showingProof; Breakdown(); };
        List("Owners").SelectionChanged += delegate { showingProof = false; Breakdown(); };
        Btn("Diagnose").Click += delegate { Diagnose(); };
        Btn("Verify").Click += delegate { VerifyInstallation(); };
        Btn("PickLibrary").Click += delegate { Choose("DefaultParent"); };
        Btn("UseLibrary").Click += async delegate { await Work(SaveLibrary, "正在检查新位置…"); };
        Btn("Installs").Click += delegate { focusStorage = App.Home; filterSpace = "Install"; Go("Space"); };
        Btn("GoPlay").Click += delegate { Go("Library"); };
        Btn("Play").Click += async delegate { await Work(Play, "正在校验发布文件并启动本机试玩…"); };
        Find<ComboBox>("Sites").SelectionChanged += delegate {
            var item = Find<ComboBox>("Sites").SelectedItem as ComboBoxItem;
            if (item != null && SelectedPath() != null) selectedSites[SelectedPath()] = item.Tag.ToString();
            Btn("Play").IsEnabled = item != null && !busy;
        };
        List("Instances").SelectionChanged += delegate { if (!refreshingRuns) SessionDetails(); };
        timer.Interval = TimeSpan.FromSeconds(2);
        timer.Tick += delegate {
            if (!busy && window.IsVisible && window.WindowState != WindowState.Minimized) Poll();
        };
        Btn("WebRuns").Click += delegate { SelectRuns(RunView.Web); };
        Btn("WindowsRuns").Click += delegate { SelectRuns(RunView.Windows); };
        Btn("BudgetRuns").Click += delegate { SelectRuns(RunView.Budget); };
        Btn("Poll").Click += delegate { ReadRuns(); };
        Btn("CompareBudget").Click += delegate { ReadBudget(); };
        Btn("ClearBudget").Click += delegate { Field("BudgetMiB").Clear(); ReadBudget(); };
        Field("BudgetMiB").TextChanged += delegate {
            if (runs != RunView.Budget || readingBudget) return;
            Show("BudgetBar", false);
            Label("BudgetResult").Foreground = (Brush)window.Resources["Dim"];
            Label("BudgetResult").Text = "按 Enter 比较最新用量，留空只看用量。";
        };
        Field("BudgetMiB").KeyDown += delegate(object sender, KeyEventArgs e) {
            if (e.Key == Key.Enter) { e.Handled = true; ReadBudget(); }
        };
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
        // Do not keep displaying results from an earlier scope during a refresh.
        totals = null;
        spaceRows.Clear();
        List("Owners").ItemsSource = null;
        Breakdown();
        Label("Scope").Text = "";
        Label("Scope").ToolTip = null;
        Label("Total").ToolTip = null;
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
            // Navigation stays usable during a scan. A later click on another
            // project's usage must win without starting a second traversal.
            FilterSpace(filterSpace, focusStorage ?? select);
            if (page == "Space") Note("工作区按归属去重。可重建量为估算上限，现有文件全部保留。");
        } catch (Exception ex) {
            totals = null;
            spaceRows.Clear();
            List("Owners").ItemsSource = null;
            Label("Total").Text = "统计未完成，请检查工作区路径后重试。";
            Label("Scope").Text = "";
            if (page == "Space") Error(ex);
        } finally {
            focusStorage = null;
            measuring = false;
            Find<ProgressBar>("Busy").IsIndeterminate = busy;
            Btn("Measure").IsEnabled = true;
        }
    }
    private void Breakdown() {
        var panel = Find<StackPanel>("Breakdown");
        panel.Children.Clear();
        Show("Proof", false);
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
        if (data.ContainsKey("copy")) Line(panel, "副本 " + Get(data, "copy") + "   ·   已匹配的异地缓存按工程归属统计", 12);
        if (data.ContainsKey("status") && Get(data, "status") != "ready")
            Line(panel, Get(data, "status") == "changed" ? "启动器与安装清单不符，请核对原件。" : "安装文件不全，请核对工作包来源。", 13, "Gold");
        if (Rows(data, "outputs").Any() || Rows(data, "evidence").Any() || CopyLinks(data).Any()) {
            Show("Proof", true);
            Btn("Proof").Content = showingProof ? "返回分类统计" : "查看产物与来源";
            if (showingProof) { Evidence(panel, data); return; }
        }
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

    private IEnumerable<Row> CopyLinks(Json data) {
        var copies = data.ContainsKey("uses") ? data["uses"] as System.Collections.IEnumerable : null;
        if (copies == null) return Enumerable.Empty<Row>();
        var ids = new HashSet<string>(copies.OfType<string>());
        return spaceRows.Where(r => ids.Contains(Get(r.Data, "copy")));
    }
    private static string Integrity(Json check, string key) {
        switch (Get(check, key)) {
            case "verified": return "与清单一致";
            case "protected": return "含个人数据，已单列";
            case "changed": return "存在差异，请保留原件";
            case "absent": return "范围内未发现";
            default: return "未核对";
        }
    }
    private void Evidence(StackPanel panel, Json data) {
        foreach (var link in CopyLinks(data)) {
            Line(panel, "已关联   " + link.Title, 14, "", 17);
            Line(panel, "副本 " + Get(link.Data, "copy") + "    " + link.Folder, 12);
        }
        foreach (var item in Rows(data, "evidence")) {
            Line(panel, Get(item, "reason"), 13, "", 17);
            Line(panel, Get(item, "path"), 12);
        }
        var outputs = Rows(data, "outputs").ToList();
        if (outputs.Count == 0) return;
        Line(panel, "发行清单   ·   " + outputs.Count + " 份", 16, "", 17);
        Line(panel, "展开目录与同名 ZIP 分开核对。历史交付原样保留，个人数据不参与内容校验。", 12);
        foreach (var item in outputs) {
            var check = Child(item, "integrity");
            string profile = Get(item, "profile");
            string folder = Get(item, "path");
            string flavor = profile == "release" ? "玩家" : profile == "dev" ? "共创" : "测试";
            Line(panel, (Get(item, "platform") == "web" ? "Web" : "Windows") + " " + flavor +
                "   ·   v" + Get(item, "version") + "   ·   " + Short(Get(item, "identity")), 14, "", 17);
            Line(panel, folder, 12).ToolTip = Get(item, "manifest");
            foreach (string key in new[] { "expanded", "archive" }) {
                var size = Child(item, key + "Size");
                string usage = Count(size, "files") == 0 ? "" : Summary(size) + "   ·   ";
                Line(panel, (key == "expanded" ? "展开   " : "ZIP     ") + usage + Integrity(check, key),
                    12, Get(check, key) == "verified" ? "Mint" : Get(check, key) == "absent" ? "Dim" : "Gold");
            }
            if (Get(check, "expanded") == "changed")
                Line(panel, "修改 " + Get(check, "changedFiles") + "    缺失 " + Get(check, "missingFiles") +
                    "    新增 " + Get(check, "extraFiles"), 12, "Gold");
        }
    }

    private Json exportPlan, exported;
    private string ExportPlatform() { return Find<RadioButton>("ExportWindows").IsChecked == true ? "windows" : "web"; }
    private bool ExportDev() { return Find<RadioButton>("ExportDev").IsChecked == true; }
    private bool ArchiveOnly() { return Find<CheckBox>("ArchiveOnly").IsChecked == true; }
    private static string Duration(Json work, string key) {
        double ms;
        if (!Double.TryParse(Get(work, key), out ms)) return "—";
        return ms < 1000 ? ms.ToString("0") + " 毫秒" : (ms / 1000).ToString("0.00") + " 秒";
    }
    private void WireExport() {
        Btn("ExportGame").Click += async delegate { await Work(PrepareExport, "正在核对工程来源与导出设置…"); };
        Btn("ExportBack").Click += delegate { Go("Library"); };
        Btn("ChooseOutput").Click += delegate { Choose("OutputParent"); };
        foreach (string id in new[] { "ExportWeb", "ExportWindows", "ExportRetail", "ExportDev" })
            Find<RadioButton>(id).Checked += delegate { ExplainExport(); };
        Field("OutputParent").TextChanged += delegate { ExplainExport(); };
        Find<CheckBox>("ArchiveOnly").Checked += delegate { ExplainExport(); };
        Find<CheckBox>("ArchiveOnly").Unchecked += delegate { ExplainExport(); };
        Btn("StartExport").Click += async delegate { await Work(ExportPlayer, "正在构建游戏…"); };
        Btn("ShowOutput").Click += delegate {
            try {
                string path = Get(exported, "output");
                CheckAbsolute(path);
                if (!Directory.Exists(path)) throw new Exception("导出目录已移动，请检查上方路径。");
                openAddress(path);
            } catch (Exception ex) { Error(ex); }
        };
        Btn("CopyOutput").Click += delegate {
            try { copyText(Get(exported, "archive")); Note("已复制 ZIP 路径。"); }
            catch (Exception ex) { Error(ex); }
        };
    }
    private async Task PrepareExport() {
        var row = List("Projects").SelectedItem as Row;
        if (row == null) return;
        string expected = Get(row.Data, "id") + "/" + Get(row.Data, "copy");
        exportPlan = await Query("hub", "export", row.Folder, "--preview", "--expect", expected);
        if (closed) return;
        Go("Export");
        Label("ExportTitle").Text = Get(exportPlan, "title");
        Label("ExportSource").Text = "ID " + Get(exportPlan, "project") + "   ·   副本 " +
            Get(exportPlan, "copy") + "\n" + Get(exportPlan, "source");
        Field("OutputParent").Text = Get(exportPlan, "parent");
        Find<RadioButton>("ExportRetail").IsChecked = true;
        Find<CheckBox>("ArchiveOnly").IsChecked = false;
        Find<ScrollViewer>("ExportScroll").ScrollToTop();
        ExplainExport();
        Note("先确认平台、版本和保存位置。C++ 首次编译可能需要几分钟。");
    }
    private void ExplainExport() {
        if (exportPlan == null) return;
        Show("ExportIssue", false);
        Show("ExportResult", false);
        string parent = Field("OutputParent").Text;
        bool ready = !String.IsNullOrWhiteSpace(parent);
        Btn("StartExport").IsEnabled = ready;
        Label("ExportDestination").Text = ready ? "导出到    " + CompactPath(parent) : "请选择导出父目录";
        Label("ExportDestination").ToolTip = Field("OutputParent").ToolTip = parent;
        Json choices = Child(Child(exportPlan, "storageOptions"), ExportPlatform());
        Label("StorageNote").Text = Get(choices, ExportDev() ? "dev" : "release");
        ExplainDocuments(Child(exportPlan, "documents"));
        Label("ExportLayout").Text = ArchiveOnly() ? "节省磁盘空间，试玩时请先解压。" :
            "另存一份展开的游戏，方便本机检查。";
        if (!busy && page == "Export") Note("每次都会生成一份新的本地游戏包。");
    }
    private void ExplainDocuments(Json documents) {
        var files = Rows(documents, "included").Select(row => Get(row, "source")).ToList();
        string guide = files.Remove("PLAY.md") ? "README.md（含 PLAY.md）" : "自动生成 README.md";
        if (ExportDev()) guide += "、PLAYTEST.md";
        if (files.Count > 0) guide += "、" + String.Join("、", files);
        Label("ExportNotes").Text = "随包说明    " + guide +
            "    ·    引擎许可说明 LICENSES/（" + Count(documents, "engineLicenses") + " 个文件）";
        long omitted = Count(documents, "omittedCount");
        Show("OmittedNotes", omitted > 0);
        if (omitted == 0) return;
        string names = String.Join("、", Rows(documents, "omitted").Take(4).Select(row => Get(row, "name")));
        if (omitted > 4) names += " 等 " + omitted + " 项";
        Label("OmittedNotes").Text = "工程中的 " + names +
            " 未随包导出。请把需要的署名补入根目录的 NOTICE.txt 后重新打开本页。";
    }
    private async Task ExportPlayer() {
        ExplainExport();
        string platform = ExportPlatform(), parent = Field("OutputParent").Text;
        string flavor = ExportDev() ? "共创体验版" : "正式版";
        string title = (platform == "web" ? "Web" : "Windows") + " " + flavor;
        var elapsed = System.Diagnostics.Stopwatch.StartNew();
        var clock = new System.Windows.Threading.DispatcherTimer { Interval = TimeSpan.FromSeconds(1) };
        clock.Tick += delegate {
            if (!closed && page == "Export")
                Note("正在构建并导出 " + title + "    ·    " + (int)elapsed.Elapsed.TotalSeconds + " 秒");
        };
        try {
            CheckAbsolute(parent);
            var args = new List<string> { "hub", "export", Get(exportPlan, "source"),
                "--expect", Get(exportPlan, "expected"), "--platform", platform, "--dest", parent, "-j", "3" };
            if (ExportDev()) args.Add("--dev");
            if (ArchiveOnly()) args.Add("--zip-only");
            clock.Start();
            exported = await Query(args.ToArray());
            if (closed) return;
            Label("ExportSummary").Text = title + " 已导出    ·    " + Size(Count(exported, "bytes")) +
                "    ·    " + Get(exported, "files") + " 个文件";
            var work = Child(exported, "work");
            Label("ExportTiming").Text = "构建 " + Duration(work, "buildMs") +
                "    ·    打包 " + Duration(work, "packageMs") + "    ·    展开大小 " + Size(Count(work, "sourceBytes"));
            Label("ExportTiming").ToolTip = "复制 " + Duration(work, "copyMs") + "    写入 ZIP " + Duration(work, "zipMs") +
                "    重读核对 " + Duration(work, "crcMs");
            Label("ArchivePath").Text = Get(exported, "archive");
            Label("ArchiveDigest").Text = "SHA-256    " + Get(exported, "sha256");
            Show("ExportResult", true);
            Find<Border>("ExportResult").BringIntoView();
            Note("已生成独立 ZIP 和校验清单。", false, Get(exported, "archive") + "\n" + Get(exported, "storage"));
        } catch (Exception ex) {
            Label("ExportIssue").Text = String.Join("\n", ex.GetBaseException().Message.Split('\n').Take(2));
            Show("ExportIssue", true);
            Label("ExportIssue").BringIntoView();
            throw;
        } finally { clock.Stop(); }
    }

    private async void VerifyInstallation() {
        Btn("Verify").IsEnabled = false;
        var label = Label("VerifyDetails");
        Show("VerifyDetails", true);
        label.Foreground = (Brush)window.Resources["Dim"];
        label.Text = "正在校验引擎、创作工具、Studio 和随包组件…";
        try {
            var result = await Query("hub", "verify");
            label.Text = "通过 SHA-256 校验    ·    " + Get(result, "checked") + " 个文件    ·    " +
                Get(result, "elapsedMs") + " ms    ·    " + Get(result, "scope");
            label.Foreground = (Brush)window.Resources["Mint"];
        } catch (Exception ex) {
            label.Text = ex.GetBaseException().Message;
            label.Foreground = (Brush)window.Resources["Gold"];
            if (page == "Setup") Error(ex);
        } finally { Btn("Verify").IsEnabled = true; }
    }
    private async void Diagnose() {
        Btn("Diagnose").IsEnabled = false;
        Btn("UseLibrary").IsEnabled = false;
        var panel = Find<StackPanel>("EnvironmentInfo");
        panel.Children.Clear();
        Line(panel, "正在检查构建工具、浏览器与资源制作环境…", 13, "Mint");
        try {
            settings = await Query("hub", "doctor");
            Field("DefaultParent").Text = Get(settings, "library");
            panel.Children.Clear();
            Line(panel, "当前工作包   v" + Get(settings, "version") + "   " + Short(Get(settings, "revision")), 16, "", 1);
            Line(panel, Get(settings, "home"), 12);
            Line(panel, "工作区", 15, "", 14);
            Line(panel, Get(settings, "root"), 13, "Mint");
            Line(panel, "本机范围设置    " + Get(settings, "config"), 12);
            Line(panel, "开发工具    ·    Python " + Get(settings, "python"), 15, "", 16);
            Json targets = Child(settings, "targets");
            var names = nativeOnly ? new[] { "Windows", "Studio" } : webOnly ? new[] { "Web", "Studio" } :
                new[] { "Windows", "Studio", "Web" };
            string studioTarget = webOnly ? "studio-web" : "studio-windows";
            Line(panel, String.Join("     ", names.Select(name => name +
                (Yes(Child(targets, name == "Studio" ? studioTarget : name.ToLowerInvariant()), "ready") ?
                    " 已就绪" : " 待配置"))), 14, "");
            foreach (Json check in Rows(settings, "checks").OrderBy(row => Yes(row, "optional")).ThenBy(row => Yes(row, "ready"))) {
                bool ready = Yes(check, "ready");
                bool optional = Yes(check, "optional");
                string status = ready ? "    已找到" : optional ? "    可选" : "    待配置";
                Line(panel, Get(check, "title") + status, 13, ready ? "Mint" : optional ? "Dim" : "Gold", 14);
                if (!ready) Line(panel, Get(check, "remedy"), 13, "");
                Line(panel, Get(check, "detail"), 12);
            }
            if (page == "Setup") Note("检查只探测工具和依赖。新建工程并运行可验证实际编译和图形支持。");
            Btn("UseLibrary").IsEnabled = true;
        } catch (Exception ex) {
            panel.Children.Clear();
            Line(panel, ex.GetBaseException().Message, 13, "Gold");
            if (page == "Setup") Error(ex);
        }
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


    private void SelectRuns(RunView view) {
        runs = view;
        timer.Stop();
        Active("WindowsRuns", view == RunView.Windows);
        Active("WebRuns", view == RunView.Web);
        Active("BudgetRuns", view == RunView.Budget);
        Show("WebPanel", view == RunView.Web);
        Show("LivePanel", view == RunView.Windows);
        Show("BudgetPanel", view == RunView.Budget);
        Btn("Poll").IsEnabled = !(view == RunView.Windows ? readingLive : view == RunView.Web ? polling : readingBudget);
        Label("RunSummary").Text = "正在核对本安装的实例…";
        if (view == RunView.Web) {
            Note("此处列出本工作包登记的网页试玩。工作台与旧服务仍由各自入口管理。");
            timer.Start();
        } else if (view == RunView.Windows) Note("只读取当前工作包的调试记录。使用原任务的 live 命令控制或关闭。");
        else Note("按 F5 更新。本次预算仅供比较，关闭中心后清空。不会限制进程或停止试玩。");
        ReadRuns();
    }
    private void ReadRuns() {
        if (runs == RunView.Web) Poll();
        else if (runs == RunView.Windows) ReadLive();
        else ReadBudget();
    }
    private async void ReadBudget() {
        if (readingBudget || closed || runs != RunView.Budget) return;
        var input = Field("BudgetMiB");
        var result = Label("BudgetResult");
        var panel = Find<StackPanel>("BudgetInfo");
        var summary = Label("RunSummary");
        string value = input.Text.Trim();
        panel.Children.Clear();
        Show("BudgetBar", false);
        int limit;
        if (value.Length != 0 && (!Int32.TryParse(value, NumberStyles.None, CultureInfo.InvariantCulture, out limit) || limit <= 0)) {
            summary.Text = "尚未比较。";
            result.Text = "请输入以 MiB 为单位的正整数，或清除预算只看用量。";
            result.Foreground = (Brush)window.Resources["Gold"];
            input.Focus(); input.SelectAll();
            return;
        }
        readingBudget = true;
        input.IsReadOnly = true;
        Btn("CompareBudget").IsEnabled = Btn("ClearBudget").IsEnabled = Btn("Poll").IsEnabled = false;
        result.Text = "正在读取工作集…";
        result.Foreground = (Brush)window.Resources["Dim"];
        try {
            var data = value.Length == 0 ? await Query("hub", "budget") : await Query("hub", "budget", "--memory-mib", value);
            if (closed || page != "Run" || runs != RunView.Budget) return;
            long used = Count(data, "workingSetBytes"), budget = Count(data, "budgetBytes");
            long missing = Count(data, "running") - Count(data, "measured"), unknown = Count(data, "unknown");
            string status = Get(data, "status");
            summary.Text = "本安装   ·   " + Count(data, "running") + " 个活动进程   ·   已测 " + Count(data, "measured") +
                " 个   ·   未确认登记 " + unknown + " 条   ·   更新于 " + DateTime.Now.ToString("HH:mm:ss");
            string detail = status == "over" ? "超出预算 " + Size(used - budget) :
                status == "incomplete" ? "数据不全，暂无法判断" :
                status == "within" ? "预算内，还余 " + Size(budget - used) : "未设预算";
            string measured = missing > 0 && Count(data, "measured") == 0 ? "工作集未测得" : "已测合计  " + Size(used);
            result.Text = measured + "    ·    " + detail;
            result.Foreground = (Brush)window.Resources[status == "over" || status == "incomplete" ? "Gold" : "Mint"];
            if (budget > 0 && Count(data, "measured") > 0) {
                var bar = Find<ProgressBar>("BudgetBar");
                bar.Maximum = budget; bar.Value = Math.Min(used, budget);
                bar.Foreground = result.Foreground;
                bar.ToolTip = Size(used) + " / " + Size(budget);
                Show("BudgetBar", true);
            }
            if (missing > 0 || unknown > 0)
                Line(panel, "未计入 " + missing + " 个未测得工作集的进程和 " + unknown + " 条未确认登记，请到对应会话页核对。", 13, "Gold", 0);
            var rows = Rows(data, "processes").OrderByDescending(r => Count(r, "workingSetBytes")).ToList();
            if (rows.Count == 0)
                Line(panel, "尚未发现已核对的活动进程。可先在工程库启动网页试玩，再回来比较。", 14, "", 5);
            foreach (Json row in rows) {
                bool web = Get(row, "kind") == "web";
                string size = Get(row, "workingSetBytes").Length == 0 ? "未测得" : Size(Count(row, "workingSetBytes"));
                string peak = Get(row, "peakWorkingSetBytes").Length == 0 ? "未测得" : Size(Count(row, "peakWorkingSetBytes"));
                string cpu = Get(row, "cpuMs").Length == 0 ? "未测得" : (Count(row, "cpuMs") / 1000d).ToString("N2") + " 秒";
                Line(panel, Get(row, "title", Get(row, "project")) + "    ·    " + size, 15, "", panel.Children.Count == 0 ? 0 : 16);
                Line(panel, (web ? "网页服务   ·   " + Get(row, "owner") : "Windows 调试") + "   ·   PID " + Get(row, "pid") +
                    "   ·   副本 " + Get(row, "copy") + "   ·   峰值 " + peak + "   ·   累计处理器时间 " + cpu, 12);
            }
        } catch (Exception ex) {
            if (page == "Run" && runs == RunView.Budget) {
                summary.Text = "内存预算未更新。";
                result.Text = ex.GetBaseException().Message;
                result.Foreground = (Brush)window.Resources["Gold"];
            }
        } finally {
            readingBudget = false; input.IsReadOnly = false;
            Btn("CompareBudget").IsEnabled = Btn("ClearBudget").IsEnabled = true;
            if (runs == RunView.Budget) Btn("Poll").IsEnabled = true;
        }
    }
    private async void ReadLive() {
        if (readingLive || closed || runs != RunView.Windows) return;
        readingLive = true;
        Btn("Poll").IsEnabled = false;
        var panel = Find<StackPanel>("LiveInfo");
        panel.Children.Clear();
        try {
            var data = await Query("hub", "live");
            if (closed || page != "Run" || runs != RunView.Windows) return;
            var names = new Dictionary<string, string> {
                { "running", "运行中" }, { "exited", "已退出" }, { "legacy", "旧版登记" },
                { "stale", "已过期" }, { "modified", "登记有变化" }, { "unknown", "状态未知" }
            };
            var rows = Rows(data, "live").OrderByDescending(r => Get(r, "state") == "running").ToList();
            string memory = Count(data, "measured") == 0 ? "" : "    ·    已测 " + Get(data, "measured") +
                " 个进程的工作集合计 " + Size(Count(data, "workingSetBytes"));
            Label("RunSummary").Text = Get(data, "running") + " 个活动实例    ·    " + rows.Count + " 条记录" + memory;
            if (rows.Count == 0) Line(panel, "没有发现 Windows 调试实例", 17, "", 0);
            Line(panel, "仅检查本安装的构建目录    " + Get(data, "buildRoot"), 12, "Dim", 2);
            Line(panel, "按 F5 更新。工作集为进程当前驻留的内存，多个进程可能包含相同的共享页。", 12);
            foreach (Json item in rows) {
                string state = Get(item, "state");
                bool active = state == "running";
                Line(panel, Get(item, "title", Get(item, "project", "调试实例")) +
                    "    ·    " + (names.ContainsKey(state) ? names[state] : "状态未知"), 16, active ? "Mint" : "", 19);
                if (active) {
                    string usage = item.ContainsKey("workingSetBytes") ? Size(Count(item, "workingSetBytes")) : "未测得";
                    Line(panel, "PID " + Get(item, "pid") + "    ·    工作集 " + usage +
                        "    ·    副本 " + Get(item, "copy", "—") + (Yes(item, "dev") ? "    ·    共创" : "    ·    测试"), 13, "");
                    if (item.ContainsKey("peakWorkingSetBytes") && item.ContainsKey("cpuMs"))
                        Line(panel, "工作集峰值 " + Size(Count(item, "peakWorkingSetBytes")) +
                            "    ·    累计处理器时间 " + (Count(item, "cpuMs") / 1000d).ToString("N2") + " 秒", 12);
                    DateTimeOffset started;
                    if (DateTimeOffset.TryParse(Get(item, "startedAt"), out started))
                        Line(panel, "启动于  " + started.LocalDateTime.ToString("yyyy-MM-dd HH:mm:ss"), 12);
                }
                if (Get(item, "path").Length > 0) Line(panel, "工程   " + Get(item, "path"), 12);
                Line(panel, "构建   " + Get(item, "buildDir"), 12);
                Line(panel, Get(item, "message"), 12, active || state == "exited" ? "Dim" : "Gold");
            }
        } catch (Exception ex) {
            if (page == "Run" && runs == RunView.Windows) {
                Label("RunSummary").Text = "暂时无法核对调试实例。请检查构建目录后重试。";
                Error(ex);
            }
        } finally { readingLive = false; if (runs == RunView.Windows) Btn("Poll").IsEnabled = true; }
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
    private static string RunSubtitle(Json row) {
        if (Get(row, "reason") == "foreign_install") return "请从原工作包查看";
        if (!Live(row)) return Get(row, "owner", "未知") + "   ·   实例 " + Short(Get(row, "id"));
        return Get(row, "owner", "未知") + "   ·   " + Get(row, "url", Short(Get(row, "id")));
    }
    private Json Session() {
        var row = List("Instances").SelectedItem as Row;
        return row == null ? null : row.Data;
    }
    private async void Poll() {
        if (polling || closed || runs != RunView.Web) return;
        polling = true;
        Btn("Poll").IsEnabled = false;
        try {
            var data = await Query("session", "list");
            if (page != "Run" || closed || runs != RunView.Web) return;
            var rows = Rows(data, "sessions").OrderByDescending(item => Live(item))
                .ThenByDescending(item => Get(item, "startedAt"))
                .Select(item => new Row(item, Get(item, "title", "未知会话"), RunSubtitle(item),
                                         Status(item), Live(item) ? "▶" : "■")).ToList();
            int count = rows.Count(r => Live(r.Data));
            timer.Interval = TimeSpan.FromSeconds(count > 0 ? 1.5 : 6);
            string id = focusSession ?? Get(Session(), "id");
            focusSession = null;
            // Rebinding briefly clears SelectedItem. Do not collapse the transfer
            // form or discard a selected address while someone is using it.
            refreshingRuns = true;
            try { SelectRows("Instances", rows, r => Get(r.Data, "id") == id); }
            finally { refreshingRuns = false; }
            Show("NoSessions", rows.Count == 0);
            Show("SessionPanel", rows.Count > 0);
            string memory = Count(data, "measured") == 0 ? "" : "   ·   服务工作集 " +
                Size(Count(data, "workingSetBytes")) + "（不含浏览器）";
            Label("RunSummary").Text = "本安装   ·   " + count + " 个活动会话   ·   " + rows.Count +
                " 条记录" + memory + "     普通试玩可短暂重连，常驻服务需手动停止。";
            SessionDetails();
        } catch (Exception ex) {
            if (page == "Run" && runs == RunView.Web) {
                List("Instances").ItemsSource = null;
                Label("RunSummary").Text = "无法核对会话。请刷新后重试。";
                Error(ex);
            }
        } finally { polling = false; if (runs == RunView.Web) Btn("Poll").IsEnabled = true; }
    }
    private void SessionDetails() {
        var current = Session();
        var panel = Find<StackPanel>("SessionInfo");
        panel.Children.Clear();
        bool active = Live(current);
        bool controlled = active && Get(current, "owner") == "hub";
        string id = Get(current, "id");
        string control = id + "/" + Get(current, "revision");
        if (selectedSession != control) {
            Field("Owner").Clear();
            Find<ScrollViewer>("RunScroll").ScrollToTop();
            selectedSession = control;
        }
        Btn("Stop").IsEnabled = controlled && !busy;
        Btn("Visit").IsEnabled = controlled && !busy;
        Find<StackPanel>("Release").IsEnabled = controlled && !busy;
        Show("Release", controlled);
        Show("RunButtons", controlled);
        Show("Address", active);
        string url = active ? Get(current, "url") : "";
        if (Field("Address").Text != url) Field("Address").Text = url;
        if (current == null) return;
        if (Get(current, "reason") == "foreign_install") {
            Line(panel, "来自其他安装位置的试玩登记", 17, "", 1);
            Line(panel, "此工作包无法控制该服务。请在启动它的原工作包中核对会话。", 13, "Gold", 12);
            Line(panel, "实例 " + id, 12);
            return;
        }
        string mode = Get(current, "mode");
        string usage = mode == "persistent" ? "常驻" : mode == "test" ? "限时测试" : "随页面结束";
        Line(panel, Get(current, "title", "未知会话"), 17, "", 1);
        Line(panel, Status(current) + "    ·    " + usage, 14, active ? "Mint" : "Gold");
        Line(panel, "负责人   " + Get(current, "owner", "未知") + "    ·    修订 " + Get(current, "revision", "—"));
        Line(panel, "实例 " + Get(current, "id"), 12);
        Line(panel, "副本 " + Get(current, "copy", "—") + "   ·   PID " + Get(current, "pid", "—"), 12);
        if (active && current.ContainsKey("workingSetBytes"))
            Line(panel, "服务进程工作集   " + Size(Count(current, "workingSetBytes")) + "    ·    不含浏览器", 12);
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
