# Used only by desktop_hub.py in an isolated Windows desktop. Render the WPF
# visual itself. Never capture the screen or navigate the default browser.
param([string]$Install, [string]$Out, [string]$Mode, [string]$Work)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
if ($env:IFSCAPE_TEST_DESKTOP -notlike 'IfscapeQA-*') { throw 'Use tests/support/isolated_desktop.py.' }
Add-Type -AssemblyName PresentationFramework,WindowsBase,PresentationCore

$clock = [Diagnostics.Stopwatch]::StartNew()
$api = [Reflection.Assembly]::LoadFrom("$Install\Ifscape.exe")
$type = $api.GetType('Launcher')
$flags = [Reflection.BindingFlags]'Instance,NonPublic,Public'
$arguments = [object[]]::new(3)
$arguments[0] = [string[]]@()
# The parent consumes these private URLs in memory with its own Chromium.
$arguments[1] = [Action[string]]{ param($url); [Console]::WriteLine('OPEN ' + $url) }
# Keep the system clipboard untouched.
$arguments[2] = [Action[string]]{ param($value); $script:copied = $value }
$launcher = $type.GetConstructors($flags)[0].Invoke($arguments)
$window = $type.GetField('window', $flags).GetValue($launcher)
[Threading.SynchronizationContext]::SetSynchronizationContext(
    [Windows.Threading.DispatcherSynchronizationContext]::new($window.Dispatcher))
$window.ShowInTaskbar = $false
$window.ShowActivated = $false

function Get-HubControl([string]$id) { $window.FindName($id) }
function Get-HubDigest([string]$path) {
    $hash = [Security.Cryptography.SHA256]::Create()
    $stream = [IO.File]::OpenRead($path)
    try { [BitConverter]::ToString($hash.ComputeHash($stream)) }
    finally { $stream.Dispose(); $hash.Dispose() }
}
function Wait-HubReady([scriptblock]$predicate, [int]$seconds=15) {
    $until = [datetime]::UtcNow.AddSeconds($seconds)
    do {
        $window.Dispatcher.Invoke([Action]{}, [Windows.Threading.DispatcherPriority]::ApplicationIdle)
        if (& $predicate) { return }
        if ([datetime]::UtcNow -gt $until) { throw ("Timeout. " + (Get-HubControl 'Status').Text) }
        Start-Sleep -Milliseconds 25
    } while ($true)
}
function Invoke-HubButton([string]$id) {
    $control = Get-HubControl $id
    if (!$control.IsEnabled -or !$control.IsVisible) { throw "Unavailable: $id" }
    $control.RaiseEvent([Windows.RoutedEventArgs]::new([Windows.Controls.Button]::ClickEvent))
}
function Export-HubView([string]$id) {
    $window.UpdateLayout()
    $window.Dispatcher.Invoke([Action]{}, [Windows.Threading.DispatcherPriority]::ApplicationIdle)
    $visual = $window.Content
    $frame = [Windows.Media.Imaging.RenderTargetBitmap]::new(
        [int]$visual.ActualWidth, [int]$visual.ActualHeight, 96, 96, [Windows.Media.PixelFormats]::Pbgra32)
    $frame.Render($visual)
    $encoder = [Windows.Media.Imaging.PngBitmapEncoder]::new()
    $encoder.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create($frame))
    $stream = [IO.File]::Open((Join-Path $Out ($id+'.png')), [IO.FileMode]::CreateNew)
    try { $encoder.Save($stream) } finally { $stream.Dispose() }
}
function Select-HubRow([string]$list, [string]$id) {
    $control = Get-HubControl $list
    $choices = @($control.Items | Where-Object { $_.Data.id -eq $id })
    if ($choices.Count -ne 1) { throw "Need exactly one project for $id" }
    $control.SelectedItem = $choices[0]
    $control.ScrollIntoView($choices[0])
    if ($list -eq 'Projects' -and $choices[0].Data.cover) {
        Wait-HubReady { $null -ne (Get-HubControl Cover).Source }
    }
}
function Wait-HubStudio {
    Wait-HubReady { !(Get-HubControl Busy).IsIndeterminate } 480
    if ($type.GetField('studios', $flags).GetValue($launcher).Count -ne 1) {
        throw ("Studio failed to start. " + (Get-HubControl Status).ToolTip)
    }
    [Console]::WriteLine('OPEN_MS ' + ($clock.ElapsedMilliseconds - $launched))
    Wait-HubReady { (Get-HubControl Enter).IsEnabled -and (Get-HubControl Refresh).IsEnabled } 120
}
try {
    $window.Show()
    Wait-HubReady { (Get-HubControl Refresh).IsEnabled -and (Get-HubControl Projects).Items.Count -gt 0 }
    [Console]::WriteLine('READY ' + $clock.ElapsedMilliseconds)
    $list = Get-HubControl Projects
    if ($Mode -eq 'export') {
        # workshop.py supplies a newly extracted kit and a single test project.
        Select-HubRow Projects $env:IFSCAPE_TEST_GAME
        Export-HubView 'library'
        Invoke-HubButton Fork
        (Get-HubControl Parent).Text = $Work
        (Get-HubControl GameName).Text = 'independent-preview'
        Invoke-HubButton Save
        Wait-HubReady { !(Get-HubControl Busy).IsIndeterminate }
        if (!(Get-HubControl ForkReview).IsVisible -or
            !(Get-HubControl ForkInputs).Text.Contains('game.json') -or
            (Test-Path -LiteralPath (Join-Path $Work 'independent-preview'))) {
            throw 'The independent copy preview failed or created its destination'
        }
        Export-HubView 'fork-preview'
        (Get-HubControl GameName).Text = 'another-name'
        if ((Get-HubControl ForkReview).IsVisible) { throw 'A changed destination kept the old copy preview' }
        Invoke-HubButton Back
        if ($env:IFSCAPE_TEST_NATIVE -eq '1') {
            Invoke-HubButton NativePlay
            Wait-HubReady { !(Get-HubControl Busy).IsIndeterminate } 90
            $detail = (Get-HubControl Status).ToolTip
            if ($detail -notmatch '(\d+)\n') { throw ("Failed to start the Windows player. " + $detail) }
            $native = [Diagnostics.Process]::GetProcessById([int]$Matches[1])
            # Retain the process handle. This detached game is not a child of
            # the UI driver and may exit before WaitForExit reopens its PID.
            $handle = $native.Handle
            $image = $native.MainModule.FileName
            $prefix = [IO.Path]::GetFullPath((Join-Path $Install '.local\build')) + '\'
            if (!$image.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) -or
                [IO.Path]::GetFileName($image) -ne ($env:IFSCAPE_TEST_GAME + '.exe')) {
                throw 'Unexpected native player path'
            }
            Wait-HubReady { $native.Refresh(); $native.MainWindowHandle -ne [IntPtr]::Zero } 30
            $title = $native.MainWindowTitle
            [Console]::WriteLine('NATIVE TITLE ' + $title)
            if (!$native.CloseMainWindow()) { throw 'The native window refused WM_CLOSE' }
            if (!$native.WaitForExit(15000)) { throw 'Timed out closing the native game' }
            if ($native.ExitCode -ne 0) { throw ('Native player exited with code ' + $native.ExitCode) }
            $native.Dispose()
            [Console]::WriteLine('NATIVE OK')
        }
        Invoke-HubButton SetupNav
        Wait-HubReady { (Get-HubControl Diagnose).IsEnabled -and (Get-HubControl UseLibrary).IsEnabled } 90
        Export-HubView 'diagnostics'
        Invoke-HubButton LibraryNav
        Invoke-HubButton ExportGame
        Wait-HubReady { !(Get-HubControl Busy).IsIndeterminate -and (Get-HubControl Export).IsVisible }
        if (!(Get-HubControl ExportSource).Text.Contains($env:IFSCAPE_TEST_GAME)) { throw 'Wrong export origin' }
        (Get-HubControl ExportWindows).IsChecked = $true
        (Get-HubControl ExportDev).IsChecked = $true
        if (!(Get-HubControl StorageNote).Text.Contains('F8')) { throw 'Missing playtest storage hint' }
        (Get-HubControl ExportRetail).IsChecked = $true
        (Get-HubControl OutputParent).Text = $list.SelectedItem.Folder
        Invoke-HubButton StartExport
        Wait-HubReady { !(Get-HubControl Busy).IsIndeterminate }
        if (!(Get-HubControl ExportIssue).IsVisible) { throw 'Expected rejection inside the source project' }
        Export-HubView 'invalid-output'
        (Get-HubControl OutputParent).Text = Join-Path $Work 'deliveries'
        $window.Width = 900
        $window.Height = 586
        Export-HubView 'compact'
        $first = $null
        foreach ($attempt in 1, 2) {
            (Get-HubControl ArchiveOnly).IsChecked = $attempt -eq 2
            if ((Get-HubControl ExportResult).IsVisible) { throw 'A changed option kept the previous result' }
            Invoke-HubButton StartExport
            Wait-HubReady { !(Get-HubControl Busy).IsIndeterminate } 900
            if (!(Get-HubControl ExportResult).IsVisible) {
                throw ('Export failed. ' + (Get-HubControl Status).ToolTip)
            }
            Export-HubView ('export-' + $attempt)
            Invoke-HubButton CopyOutput
            $path = (Get-HubControl ArchivePath).Text
            if ($script:copied -ne $path -or !(Test-Path -LiteralPath $path -PathType Leaf)) { throw 'Wrong ZIP path' }
            $loose = [IO.Path]::Combine([IO.Path]::GetDirectoryName($path), [IO.Path]::GetFileNameWithoutExtension($path))
            if ((Test-Path -LiteralPath $loose -PathType Container) -ne ($attempt -eq 1)) { throw 'Wrong export mode' }
            $timing = (Get-HubControl ExportTiming).Text
            if ($timing -notmatch '\d' -or $timing.Contains([char]0x2014)) {
                throw 'Missing package timings'
            }
            if ($first -eq $path) { throw 'Reused earlier ZIP' }
            if ($attempt -eq 1) {
                $first = $path
                $digest = Get-HubDigest $first
            } elseif ((Get-HubDigest $first) -ne $digest) { throw 'Replaced first export' }
            [Console]::WriteLine('ZIP ' + $path)
        }
        Invoke-HubButton ExportBack
    } elseif ($Mode -eq 'targets') {
        Invoke-HubButton NewProject
        (Get-HubControl GameName).Text = $env:IFSCAPE_TEST_TITLE
        (Get-HubControl Parent).Text = $Work
        Export-HubView 'create'
        Invoke-HubButton Examples
        if (!(Get-HubControl Locomotion).IsChecked) { throw 'Missing third-person motion starter' }
        Export-HubView 'examples'
        $launched = $clock.ElapsedMilliseconds
        Invoke-HubButton Save
        Wait-HubStudio
        if ($env:IFSCAPE_TEST_WEB -eq '1') {
            [Console]::WriteLine('WEB_NEXT')
            if ([Console]::ReadLine() -ne 'continue') { throw 'Studio verification interrupted' }
            $launched = $clock.ElapsedMilliseconds
            Invoke-HubButton WebStudio
            Wait-HubStudio
        } elseif ((Get-HubControl WebStudio).IsVisible -and $env:IFSCAPE_TEST_COMPACT -eq '1') {
            throw 'Unexpected Web target in a native-only kit'
        }
    } elseif ($Mode -eq 'create') {
        $title = $env:IFSCAPE_TEST_TITLE
        foreach ($kind in 'Flat', 'Depth') {
            Invoke-HubButton NewProject
            (Get-HubControl $kind).IsChecked = $true
            if ($kind -eq 'Depth' -and (Get-HubControl CreateForWeb).IsVisible) {
                (Get-HubControl CreateForWeb).IsChecked = $true
            }
            (Get-HubControl GameName).Text = $title
            (Get-HubControl Parent).Text = Join-Path $Work $kind
            Export-HubView "new-$kind"
            $launched = $clock.ElapsedMilliseconds
            Invoke-HubButton Save
            if ($kind -eq 'Flat' -and $env:IFSCAPE_TEST_RETRY -eq '1') {
                Wait-HubReady { !(Get-HubControl Busy).IsIndeterminate } 90
                if (!(Get-HubControl Enter).IsEnabled -or !(Get-HubControl More).IsVisible) {
                    throw 'Expected recovery after a rejected engine cache'
                }
                Export-HubView 'retry'
                [Console]::WriteLine('RETRY ' + $list.SelectedItem.Data.id)
                if ([Console]::ReadLine() -ne 'continue') { throw 'Missing corrective action' }
                $launched = $clock.ElapsedMilliseconds
                Invoke-HubButton Enter
            }
            Wait-HubStudio
            $expected = Join-Path (Join-Path $Work $kind) $title
            if ($list.SelectedItem.Folder -ne $expected) { throw 'Wrong recent project' }
            $launched = $clock.ElapsedMilliseconds
            if ($kind -eq 'Depth') {
                # Feed an absolute descriptor to the actual callback after
                # file selection. Never control a real Explorer window.
                # Join-Path wraps its pipeline output in PSObject on Windows
                # PowerShell. Reflection needs the original .NET string.
                $descriptor = [IO.Path]::Combine($expected, 'game.json')
                $type.GetMethod('Browse', $flags).Invoke($launcher, @($descriptor))
            } else {
                Invoke-HubButton Enter
            }
            Wait-HubStudio
            [Console]::WriteLine('CREATED ' + $list.SelectedItem.Data.id)
        }
        Invoke-HubButton NewProject
        (Get-HubControl GameName).Text = $title
        (Get-HubControl Parent).Text = Join-Path $Work 'Flat'
        Invoke-HubButton Save
        Wait-HubReady { !(Get-HubControl Busy).IsIndeterminate }
        if (!(Get-HubControl More).IsVisible -or !(Get-HubControl Create).IsVisible) { throw 'Expected path conflict' }
        Export-HubView 'conflict'
        Invoke-HubButton Back
        $hide = $list.SelectedItem.Data.id
        [Console]::WriteLine('HIDE_RECENT ' + $hide)
        if ([Console]::ReadLine() -ne 'continue') { throw 'Missing scope change' }
        Invoke-HubButton Refresh
        Wait-HubReady { (Get-HubControl Refresh).IsEnabled }
        if (@($list.Items | Where-Object { $_.Data.id -eq $hide }).Count -gt 0) { throw 'Stale recent still visible' }
        [Console]::WriteLine('HIDDEN ' + $hide)
        Export-HubView 'scope-refresh'
    } elseif ($Mode -eq 'play') {
        foreach ($id in $env:IFSCAPE_TEST_GAMES.Split(',')) {
            Select-HubRow Projects $id
            Invoke-HubButton Play
            Wait-HubReady { (Get-HubControl Instances).SelectedItem.Data.project -eq $id -and
                (Get-HubControl Instances).SelectedItem.Data.tabs -ge 1 }
            Export-HubView "running-$id"
            if ($id -eq $env:IFSCAPE_TEST_GAMES.Split(',')[0]) {
                Invoke-HubButton Visit
                Wait-HubReady { (Get-HubControl Instances).SelectedItem.Data.tabs -eq 2 }
                Export-HubView 'two-tabs'
                [Console]::WriteLine('CLOSE_EXTRA')
                Wait-HubReady { (Get-HubControl Instances).SelectedItem.Data.tabs -eq 1 }
            }
            Invoke-HubButton LibraryNav
        }
        Invoke-HubButton RunNav
        Wait-HubReady { @((Get-HubControl Instances).Items | Where-Object { $_.Data.tabs -ge 1 }).Count -eq 2 }
        $running = @((Get-HubControl Instances).Items | ForEach-Object { $_.Data.pid })
        Invoke-HubButton BudgetRuns
        Wait-HubReady { (Get-HubControl CompareBudget).IsEnabled }
        foreach ($process in $running) {
            if (!((Get-HubControl BudgetInfo).Children.Text -join '/').Contains('PID ' + $process)) {
                throw 'Missing Web worker in memory overview'
            }
        }
        (Get-HubControl BudgetMiB).Text = '0'
        Invoke-HubButton CompareBudget
        if ((Get-HubControl BudgetBar).IsVisible -or !(Get-HubControl BudgetResult).Text.Contains('MiB')) {
            throw 'Expected budget input recovery'
        }
        (Get-HubControl BudgetMiB).Text = '1'
        Invoke-HubButton CompareBudget
        Wait-HubReady { (Get-HubControl CompareBudget).IsEnabled }
        $bar = Get-HubControl BudgetBar
        if (!$bar.IsVisible -or $bar.Maximum -ne 1048576 -or $bar.Value -ne $bar.Maximum) {
            throw 'Expected a working set above 1 MiB'
        }
        Export-HubView budget-over
        [Console]::WriteLine('CHECK_BUDGET')
        if ([Console]::ReadLine() -ne 'continue') { throw 'Missing budget cross-check' }
        (Get-HubControl BudgetMiB).Text = '512'
        Invoke-HubButton CompareBudget
        Wait-HubReady { (Get-HubControl CompareBudget).IsEnabled }
        if (!$bar.IsVisible -or $bar.Maximum -ne 536870912 -or $bar.Value -le 0) { throw 'Wrong budget' }
        Export-HubView budget
        Invoke-HubButton ClearBudget
        Wait-HubReady { (Get-HubControl CompareBudget).IsEnabled }
        if ($bar.IsVisible -or (Get-HubControl BudgetMiB).Text.Length) { throw 'Budget not cleared' }
        Invoke-HubButton WebRuns
        Wait-HubReady { (Get-HubControl Poll).IsEnabled }
        [Console]::WriteLine('CLOSE_FIRST')
        Wait-HubReady { @((Get-HubControl Instances).Items | Where-Object { $_.Data.state -eq 'grace' }).Count -gt 0 }
        Export-HubView 'reconnect'
        Wait-HubReady { @((Get-HubControl Instances).Items | Where-Object { $_.Data.state -eq 'exited' }).Count -gt 0 }
        Export-HubView 'independent'
        [Console]::WriteLine('CLOSE_LAST')
        Wait-HubReady { @((Get-HubControl Instances).Items | Where-Object { $_.Data.state -eq 'exited' }).Count -eq 2 }
        Export-HubView 'ended'
        Invoke-HubButton LibraryNav
        Select-HubRow Projects $env:IFSCAPE_TEST_GAMES.Split(',')[0]
        (Get-HubControl Persist).IsChecked = $true
        Invoke-HubButton Play
        Wait-HubReady { (Get-HubControl Instances).SelectedItem.Data.mode -eq 'persistent' -and
            (Get-HubControl Instances).SelectedItem.Data.tabs -eq 1 }
        [Console]::WriteLine('CLOSE_PERSISTENT')
        Wait-HubReady { (Get-HubControl Instances).SelectedItem.Data.mode -eq 'persistent' -and
            (Get-HubControl Instances).SelectedItem.Data.tabs -eq 0 }
        Export-HubView persistent
        $owner = Get-HubControl Owner
        $owner.Text = 'qa-target'
        $address = Get-HubControl Address
        $address.SelectAll()
        $previous = (Get-HubControl Instances).SelectedItem
        Wait-HubReady { ![object]::ReferenceEquals($previous, (Get-HubControl Instances).SelectedItem) }
        if (!$address.SelectedText -or $address.SelectedText -ne $address.Text -or $owner.Text -ne 'qa-target') {
            throw 'A background refresh lost the selection'
        }
        [Console]::WriteLine('FORM_RETAINED')
        $owner.Clear()
        $handle = [Windows.Interop.WindowInteropHelper]::new($window).Handle.ToInt64()
        [Console]::WriteLine('CANCEL_STOP ' + $handle)
        Invoke-HubButton Stop
        [Console]::WriteLine('CONFIRM_STOP ' + $handle)
        Invoke-HubButton Stop
        Wait-HubReady { @((Get-HubControl Instances).Items | Where-Object { $_.Data.state -eq 'exited' }).Count -eq 3 }
        if ((Get-HubControl Address).Text -or (Get-HubControl Stop).IsVisible) { throw 'Inactive service still actionable' }
        Export-HubView 'persistent-ended'
    } else {
        [Console]::WriteLine('COPIES ' + (($list.Items | ForEach-Object { $_.Data.copy }) -join ','))
        if ($list.SelectedItem.Data.cover) { Wait-HubReady { (Get-HubControl Cover).Source } }
        Export-HubView library
        Invoke-HubButton Refresh
        Wait-HubReady { (Get-HubControl Refresh).IsEnabled }
        [Console]::WriteLine('RELOAD ' + (($list.Items | ForEach-Object { $_.Data.copy }) -join ','))
        (Get-HubControl Search).Text = [guid]::NewGuid().ToString('N')
        if ($list.Items.Count -or !(Get-HubControl Empty).IsVisible) { throw 'Search did not show help' }
        Export-HubView empty
        (Get-HubControl Search).Clear()
        Invoke-HubButton GuideNav
        Export-HubView guide
        Invoke-HubButton GuideNew
        (Get-HubControl GameName).Text = $env:IFSCAPE_TEST_TITLE
        Export-HubView basics
        Invoke-HubButton Examples
        Export-HubView examples
        Invoke-HubButton Back
        $ids = $env:IFSCAPE_TEST_GAMES.Split(',')
        foreach ($id in $ids) {
            Select-HubRow Projects $id
            Invoke-HubButton CopyPath
            if ($script:copied -cne $list.SelectedItem.Folder) { throw 'Copied a partial or stale project path' }
            if ($list.SelectedItem.Data.cover) { Wait-HubReady { (Get-HubControl Cover).Source } }
            Export-HubView "library-$id"
        }
        Select-HubRow Projects $ids[0]
        $measuring = $clock.ElapsedMilliseconds
        Invoke-HubButton ProjectUsage
        # A second choice while the background task runs must replace the first.
        Invoke-HubButton LibraryNav
        if (!(Get-HubControl NewProject).IsEnabled -or !(Get-HubControl Browse).IsEnabled) { throw 'Busy library' }
        $list.SelectedItem = @($list.Items | Where-Object { $_.Data.id -eq $ids[1] })[0]
        Invoke-HubButton ProjectUsage
        Wait-HubReady { (Get-HubControl Owners).Items.Count -gt 0 } 90
        if ((Get-HubControl Owners).SelectedItem.Data.id -ne $ids[1]) { throw 'Wrong storage selection' }
        [Console]::WriteLine('LAST_SELECTION ' + $ids[1])
        [Console]::WriteLine('SPACE_MS ' + ($clock.ElapsedMilliseconds - $measuring))
        [Console]::WriteLine('BYTES ' + $type.GetField('totals', $flags).GetValue($launcher).bytes)
        foreach ($id in $ids) {
            Select-HubRow Owners $id
            Export-HubView "space-$id"
            Invoke-HubButton Proof
            Export-HubView "exports-$id"
            Invoke-HubButton Proof
        }
        Invoke-HubButton InstallSpace
        Export-HubView installs
        Invoke-HubButton OtherSpace
        Export-HubView others
        Invoke-HubButton SetupNav
        Wait-HubReady { (Get-HubControl Diagnose).IsEnabled -and (Get-HubControl EnvironmentInfo).Children.Count -gt 1 } 90
        Invoke-HubButton Verify
        Wait-HubReady { (Get-HubControl Verify).IsEnabled } 120
        if (!(Get-HubControl VerifyDetails).Text.Contains(' ' + $env:IFSCAPE_TEST_VERIFIED + ' ')) {
            throw 'Installation verification disagrees with CLI'
        }
        Export-HubView settings
        Invoke-HubButton RunNav
        Wait-HubReady { (Get-HubControl Poll).IsEnabled }
        Export-HubView sessions
        Invoke-HubButton WindowsRuns
        Wait-HubReady { (Get-HubControl Poll).IsEnabled -and (Get-HubControl LiveInfo).Children.Count -gt 0 }
        Export-HubView windows
        Invoke-HubButton WebRuns
        Wait-HubReady { (Get-HubControl Poll).IsEnabled }
        Invoke-HubButton LibraryNav
        $window.Width = 900
        $window.Height = 586
        if ($list.SelectedItem.Data.cover) { Wait-HubReady { (Get-HubControl Cover).Source } }
        Export-HubView small
        $pane = [Windows.Media.VisualTreeHelper]::GetChild($list, 0)
        $tile = $list.ItemContainerGenerator.ContainerFromItem($list.SelectedItem)
        if ($tile.ActualWidth -gt $pane.ViewportWidth + 1) { throw 'Right-hand label clipped after resize' }
        Invoke-HubButton NewProject
        (Get-HubControl GameName).Text = $env:IFSCAPE_TEST_TITLE
        Export-HubView small-create
        Invoke-HubButton Examples
        Export-HubView small-examples
        $preview = Get-HubControl Destination
        if (!$preview.IsVisible -or !$preview.Text.Contains($env:IFSCAPE_TEST_TITLE) -or
            $preview.TranslatePoint([Windows.Point]::new(0,0),$window).Y + $preview.ActualHeight -gt $window.ActualHeight) {
            throw 'Creation preview unavailable'
        }
        [Console]::WriteLine('COMPACT_OK')
    }
    $window.Close()
    [Console]::WriteLine('DONE')
} catch {
    [Console]::WriteLine('FAILED ' + $_.Exception.Message + ' ' + $_.ScriptStackTrace)
    exit 1
}
