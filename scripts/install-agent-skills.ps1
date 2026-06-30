param(
    [ValidateSet("all", "codex", "claude", "opencode")]
    [string[]] $Target = @("all"),
    [switch] $ProjectLocal,
    [switch] $Force
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$skillsRoot = Join-Path $repoRoot "skills"
$skillNames = @("yada", "yada-doctor", "yada-zotero-setup")

function Resolve-Targets {
    $expanded = New-Object System.Collections.Generic.List[string]
    foreach ($item in $Target) {
        if ($item -eq "all") {
            $expanded.Add("codex")
            $expanded.Add("claude")
            $expanded.Add("opencode")
        } else {
            $expanded.Add($item)
        }
    }
    return $expanded | Select-Object -Unique
}

function Target-Root([string] $name) {
    if ($ProjectLocal) {
        switch ($name) {
            "codex" { return Join-Path $repoRoot ".codex\skills" }
            "claude" { return Join-Path $repoRoot ".claude\skills" }
            "opencode" { return Join-Path $repoRoot ".opencode\skills" }
        }
    }

    switch ($name) {
        "codex" { return Join-Path $HOME ".codex\skills" }
        "claude" { return Join-Path $HOME ".claude\skills" }
        "opencode" {
            $configRoot = if ($env:XDG_CONFIG_HOME) { $env:XDG_CONFIG_HOME } else { Join-Path $HOME ".config" }
            return Join-Path $configRoot "opencode\skills"
        }
    }
}

function Install-Link([string] $source, [string] $destination) {
    if (Test-Path -LiteralPath $destination) {
        $item = Get-Item -LiteralPath $destination -Force
        $isLink = ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0
        if (-not $Force -and -not $isLink) {
            throw "Refusing to replace non-link path: $destination. Re-run with -Force if this is intended."
        }
        Remove-Item -LiteralPath $destination -Recurse -Force
    }

    $parent = Split-Path -Parent $destination
    New-Item -ItemType Directory -Path $parent -Force | Out-Null

    if ($IsWindows -or $env:OS -eq "Windows_NT") {
        New-Item -ItemType Junction -Path $destination -Target $source | Out-Null
    } else {
        New-Item -ItemType SymbolicLink -Path $destination -Target $source | Out-Null
    }
}

foreach ($targetName in Resolve-Targets) {
    $root = Target-Root $targetName
    foreach ($skillName in $skillNames) {
        $source = Join-Path $skillsRoot $skillName
        $destination = Join-Path $root $skillName
        Install-Link $source $destination
        Write-Host "Linked $targetName skill $skillName -> $source"
    }
}
