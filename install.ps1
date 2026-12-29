<#
.SYNOPSIS
  Install compatible global agent skills on Windows.
.DESCRIPTION
  Detects installed AI agent harnesses (Antigravity, Claude Code, Codex, Pi / Shared Agents)
  and links compatible skills using NTFS directory junctions (no Administrator privileges required).
  Skips macOS-only skills (awake, fan) unless -AllOs or -Skill is specified.
#>
[CmdletBinding()]
param(
  [switch]$All,
  [switch]$AllOs,
  [string[]]$Skill = @()
)

$ErrorActionPreference = 'Stop'
$RepoDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$NonWindowsOnly = @('awake', 'fan', 'browser-use')

$AllSkills = Get-ChildItem -Path $RepoDir -Directory |
  Where-Object { Test-Path (Join-Path $_.FullName 'SKILL.md') } |
  Select-Object -ExpandProperty Name

if (-not $AllSkills) {
  throw "No skills found in $RepoDir"
}

$SelectedSkills = @()
$SkippedOs = @()

if ($Skill.Count -gt 0) {
  foreach ($s in $Skill) {
    if (-not (Test-Path (Join-Path $RepoDir "$s\SKILL.md"))) {
      throw "Skill '$s' not found in $RepoDir"
    }
    $SelectedSkills += $s
  }
} else {
  foreach ($s in $AllSkills) {
    if (-not $AllOs -and ($NonWindowsOnly -contains $s)) {
      $SkippedOs += $s
      continue
    }
    $SelectedSkills += $s
  }
}

if ($SkippedOs.Count -gt 0) {
  Write-Host "Skipped macOS/Linux-only skills on Windows: $($SkippedOs -join ', ') (use -AllOs to include)"
}

function Test-Antigravity {
  (Test-Path "$HOME\.gemini") -or
  (Test-Path "$HOME\.t3\userdata\providers\antigravity") -or
  [bool](Get-Command agy -ErrorAction SilentlyContinue) -or
  [bool](Get-Command gemini -ErrorAction SilentlyContinue)
}

function Test-Claude {
  (Test-Path "$HOME\.claude") -or [bool](Get-Command claude -ErrorAction SilentlyContinue)
}

function Test-Codex {
  (Test-Path "$HOME\.codex") -or [bool](Get-Command codex -ErrorAction SilentlyContinue)
}

function Test-AgentsOrPi {
  (Test-Path "$HOME\.agents") -or
  (Test-Path "$HOME\.pi") -or
  [bool](Get-Command pi -ErrorAction SilentlyContinue)
}

function Ensure-T3AntigravitySkillsJson {
  $agyRoot = Join-Path $HOME '.t3\userdata\providers\antigravity'
  if (-not (Test-Path $agyRoot)) { return }
  $globalSkillsDir = Join-Path $HOME '.gemini\config\skills'

  foreach ($inst in Get-ChildItem -Path $agyRoot -Directory) {
    $cfgDir = Join-Path $inst.FullName 'config'
    New-Item -ItemType Directory -Force -Path $cfgDir | Out-Null
    $skillsJson = Join-Path $cfgDir 'skills.json'

    $doc = @{ entries = @() }
    if (Test-Path $skillsJson) {
      try {
        $parsed = Get-Content $skillsJson -Raw | ConvertFrom-Json
        if ($parsed.entries) {
          $doc.entries = @($parsed.entries)
        }
      } catch {}
    }

    $already = $false
    foreach ($e in $doc.entries) {
      if ($e.path -eq $globalSkillsDir) { $already = $true; break }
    }
    if (-not $already) {
      $doc.entries += @{ path = $globalSkillsDir }
      $json = ($doc | ConvertTo-Json -Depth 5 -Compress) + "`n"
      [System.IO.File]::WriteAllText($skillsJson, $json, [System.Text.UTF8Encoding]::new($false))
      Write-Host "T3 Antigravity: registered $globalSkillsDir in $skillsJson"
    }
  }
}

function Link-Provider {
  param(
    [string]$Name,
    [scriptblock]$Check,
    [string]$TargetDir
  )

  if (-not $All -and -not (& $Check)) {
    Write-Host "Skipped $Name (harness not detected)"
    return
  }

  New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null

  foreach ($s in $SelectedSkills) {
    $src = Join-Path $RepoDir $s
    $dst = Join-Path $TargetDir $s
    if (Test-Path $dst) {
      $item = Get-Item $dst -Force
      if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        [System.IO.Directory]::Delete($dst)
      } else {
        Remove-Item -Recurse -Force $dst
      }
    }
    New-Item -ItemType Junction -Path $dst -Target $src | Out-Null
    Write-Host "${Name}: linked $dst -> $src"
  }
}

Link-Provider -Name 'Antigravity'        -Check { Test-Antigravity } -TargetDir (Join-Path $HOME '.gemini\config\skills')
if ($All -or (Test-Antigravity)) {
  Ensure-T3AntigravitySkillsJson
}
Link-Provider -Name 'Claude Code'        -Check { Test-Claude }      -TargetDir (Join-Path $HOME '.claude\skills')
Link-Provider -Name 'Codex'              -Check { Test-Codex }       -TargetDir (Join-Path $HOME '.codex\skills')
Link-Provider -Name 'Shared Agents / Pi' -Check { Test-AgentsOrPi }  -TargetDir (Join-Path $HOME '.agents\skills')

Write-Host "Done. Skills available: $($SelectedSkills -join ', ')"
