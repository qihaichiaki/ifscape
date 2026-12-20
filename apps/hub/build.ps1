param([Parameter(Mandatory)][string]$Dest, [Parameter(Mandatory)][string]$Version)
$ErrorActionPreference = 'Stop'
$fx = Join-Path $env:windir 'Microsoft.NET\Framework64\v4.0.30319'
$csc = Join-Path $fx 'csc.exe'
$icon = Join-Path $PSScriptRoot 'branding/ifscape.ico'
$common = Join-Path $PSScriptRoot 'App.cs'
if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw 'Expected a release number' }
$assembly = Join-Path $env:TEMP ("IfscapeVersion-" + [guid]::NewGuid().ToString("N") + ".cs")
[IO.File]::WriteAllText($assembly, "[assembly:System.Reflection.AssemblyFileVersion(""$Version.0"")][assembly:System.Reflection.AssemblyVersion(""$Version.0"")]")
try {
    $flags = @('/nologo', '/optimize+', '/platform:x64', '/codepage:65001', "/win32icon:$icon")
    & $csc @flags '/target:exe' "/out:$Dest\Ifscape.Cli.exe" $common $assembly
    if ($LASTEXITCODE) { throw 'CLI compilation failed' }
    & $csc @flags '/target:winexe' "/out:$Dest\Ifscape.exe" "/resource:$PSScriptRoot\Launcher.xaml,Launcher.xaml" '/define:DESKTOP' "/r:$fx\WPF\WindowsBase.dll" "/r:$fx\WPF\PresentationFramework.dll" "/r:$fx\WPF\PresentationCore.dll" '/r:System.Xaml.dll' '/r:System.Web.Extensions.dll' '/r:System.Windows.Forms.dll' $common "$PSScriptRoot\Launcher.cs" "$PSScriptRoot\HubViews.cs" "$PSScriptRoot\PlayerSettings.cs" $assembly
    if ($LASTEXITCODE) { throw 'Launcher compilation failed' }
} finally {
    Remove-Item -LiteralPath $assembly
}
