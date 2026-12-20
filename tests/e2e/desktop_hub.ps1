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
function Test-HubPlayer {
    # Only workshop.py's disposable new project is ever a write target here.
    $folder = (Get-HubControl Projects).SelectedItem.Folder
    if (!$env:IFSCAPE_TEST_PLAYER_COPY -or $folder -cne $env:IFSCAPE_TEST_PLAYER_COPY) {
        throw 'Expected the newly created player settings fixture'
    }
    $game = Join-Path $folder 'game.json'
    $icon = Join-Path $folder 'assets\icon.ico'
    $cover = Join-Path $folder 'cover.png'
    $image = Join-Path $Install 'Engine\templates\locomotion\cover.png'
    $oldCover = Get-HubDigest $cover
    $reference = Get-HubDigest $image
    $oldIcon = if (Test-Path -LiteralPath $icon) { Get-HubDigest $icon }
    $original = Get-HubDigest $game
    $initial = (Get-HubControl Name).Text
    $title = $initial + ' - 2'
    Invoke-HubButton EditPlayer
    Wait-HubReady { !(Get-HubControl Busy).IsIndeterminate }
    if (!(Get-HubControl Player).IsVisible -or (Get-HubControl PlayerTitle).Text -ne $initial -or
        !(Get-HubControl PlayerIdentity).Text.Contains($env:IFSCAPE_TEST_GAME)) {
        throw ('Wrong project on player settings page: ' + (Get-HubControl Status).ToolTip)
    }
    Export-HubView 'player-settings'
    (Get-HubControl PlayerTitle).Text = $title
    (Get-HubControl PlayerWidth).Text = '1366'
    (Get-HubControl PlayerHeight).Text = '768'
    $renderer = Get-HubControl PlayerRenderer
    $choices = @($renderer.Items | ForEach-Object { $_.Tag.id } | Sort-Object)
    if (($choices -join ',') -ne 'auto,d3d12,gl43' -or $renderer.SelectedItem.Tag.id -ne 'auto') {
        throw 'Incorrect Windows renderer choices or default in the installed Hub'
    }
    foreach ($id in 'auto', 'gl43', 'd3d12') {
        $renderer.SelectedItem = $renderer.Items | Where-Object { $_.Tag.id -eq $id }
        $note = (Get-HubControl RendererNote).Text
        if (!$note -or $note -ne $renderer.SelectedItem.Tag.note) { throw ('Incorrect renderer guidance for ' + $id) }
    }
    $texture = Get-HubControl PlayerTextures
    $texture.SelectedItem = $texture.Items | Where-Object { $_.Tag.id -eq 'bc7' }
    if ((Get-HubControl PlayerRenderer).SelectedItem.Tag.id -ne 'd3d12') { throw 'Missing renderer choice' }
    Invoke-HubButton SavePlayer
    Wait-HubReady { !(Get-HubControl Busy).IsIndeterminate }
    if ((Get-HubDigest $game) -ne $original -or !(Get-HubControl PlayerChanges).Text.Contains($title)) {
        throw ('Missing or destructive player preview: ' + (Get-HubControl Status).ToolTip)
    }
    (Get-HubControl PlayerWidth).Text = '1280'
    if ((Get-HubControl PlayerChanges).Text.Contains($title)) { throw 'Stale player preview survived editing' }
    (Get-HubControl PlayerHeight).Text = '720'
    (Get-HubControl PlayerFullscreen).IsChecked = $true
    (Get-HubControl PlayerScreenshots).IsChecked = $true
    foreach ($asIcon in $true, $false) {
        # Supply the chosen path directly. Do not open a shell dialog on a private desktop.
        $inputs = [object[]]::new(2)
        $inputs[0] = [bool]$asIcon
        $inputs[1] = $image.PSObject.BaseObject
        $preview = $type.GetMethod('PreviewPicture', $flags).Invoke($launcher, $inputs)
        Wait-HubReady { $preview.IsCompleted }
        [void]$preview.GetAwaiter().GetResult()
    }
    Export-HubView 'player-preview'
    if ((Get-HubDigest $game) -ne $original -or (Get-HubDigest $cover) -ne $oldCover) { throw 'Preview wrote files' }
    Invoke-HubButton SavePlayer
    Wait-HubReady { !(Get-HubControl Busy).IsIndeterminate }
    if ((Get-HubDigest $game) -eq $original -or (Get-HubControl Name).Text -ne $title) {
        throw ('Save did not update project and library: ' + (Get-HubControl Status).ToolTip)
    }
    if ((Get-HubDigest $cover) -eq $oldCover -or !(Test-Path -LiteralPath $icon -PathType Leaf)) {
        throw 'Missing cover or program icon'
    }
    $saved = Get-HubDigest $game
    Invoke-HubButton BuildPlayer
    Wait-HubReady { !(Get-HubControl Busy).IsIndeterminate }
    if (!(Get-HubControl Export).IsVisible -or (Get-HubControl ExportTitle).Text -ne $title) {
        throw ('New title missing from export page: ' + (Get-HubControl Status).ToolTip)
    }
    $notes = (Get-HubControl ExportNotes).Text
    if (!$notes.Contains('README.md') -or !$notes.Contains('LICENSES/') -or $notes.Contains('PLAYTEST.md')) {
        throw 'Wrong release documentation'
    }
    foreach ($item in @('PLAY.md', 'NOTICE.txt')) {
        if ((Test-Path -LiteralPath (Join-Path $folder $item) -PathType Leaf) -ne $notes.Contains($item)) {
            throw ('Incorrect player documentation: ' + $item)
        }
    }
    if ((Test-Path -LiteralPath (Join-Path $folder 'CREDITS.md')) -and
        !((Get-HubControl OmittedNotes).Text.Contains('CREDITS.md'))) { throw 'Missing author credits reminder' }
    Export-HubView 'player-documents'
    (Get-HubControl ExportDev).IsChecked = $true
    if (!(Get-HubControl ExportNotes).Text.Contains('PLAYTEST.md')) { throw 'Missing developer instructions' }
    Invoke-HubButton ExportBack
    Invoke-HubButton EditPlayer
    Wait-HubReady { !(Get-HubControl Busy).IsIndeterminate }
    Invoke-HubButton UndoPlayer
    Wait-HubReady { !(Get-HubControl Busy).IsIndeterminate }
    if ((Get-HubDigest $game) -ne $saved -or (Get-HubControl PlayerTitle).Text -ne $initial) {
        throw 'Undo did not require a separate confirmation'
    }
    $dimensions = $window.Width, $window.Height
    $window.Width = 900
    $window.Height = 586
    Export-HubView 'player-undo-compact'
    Invoke-HubButton SavePlayer
    Wait-HubReady { !(Get-HubControl Busy).IsIndeterminate }
    if ((Get-HubDigest $game) -ne $original -or (Get-HubControl Name).Text -ne $initial) {
        throw ('Undo did not restore original bytes: ' + (Get-HubControl Status).ToolTip)
    }
    $restored = if (Test-Path -LiteralPath $icon) { Get-HubDigest $icon }
    if ($oldIcon -ne $restored -or (Get-HubDigest $cover) -ne $oldCover -or (Get-HubDigest $image) -ne $reference) {
        throw 'Changed original artwork, icon or cover'
    }
    $window.Width, $window.Height = $dimensions
    Invoke-HubButton PlayerBack
    [Console]::WriteLine('PLAYER_SETTINGS_OK')
}
try {
    $window.Show()
    Wait-HubReady { (Get-HubControl Refresh).IsEnabled -and (Get-HubControl Projects).Items.Count -gt 0 }
    [Console]::WriteLine('READY ' + $clock.ElapsedMilliseconds)
    $list = Get-HubControl Projects
    if ($Mode -eq 'player') {
        Select-HubRow Projects $env:IFSCAPE_TEST_GAME
        Export-HubView 'library'
        Test-HubPlayer
    } elseif ($Mode -eq 'export') {
        # workshop.py supplies a newly extracted kit and a single test project.
        Select-HubRow Projects $env:IFSCAPE_TEST_GAME
        Export-HubView 'library'
        Test-HubPlayer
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
        $picker = Get-HubControl CreateForWeb
        if ($picker.IsVisible) { $picker.IsChecked = $true }
        (Get-HubControl Optics).IsChecked = $true
        if ($picker.IsEnabled -or $picker.IsChecked -or !(Get-HubControl ExampleHint).Text.Contains('DXR 1.1')) {
            throw 'The DXR starter must require Windows and show its GPU requirement'
        }
        Export-HubView 'optics'
        (Get-HubControl Locomotion).IsChecked = $true
        if ($picker.IsVisible -and !$picker.IsEnabled) { throw 'Did not restore target selection' }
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
