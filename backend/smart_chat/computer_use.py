import asyncio
import hashlib
import json
import os
import shutil
import tempfile
import uuid
from copy import deepcopy
from typing import Any


WINDOWS_UIA_HELPER_SCRIPT = r"""
param(
  [string]$RequestPath = "",
  [string]$ResultPath = ""
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$VerbosePreference = "SilentlyContinue"
$DebugPreference = "SilentlyContinue"
$InformationPreference = "SilentlyContinue"
$WarningPreference = "SilentlyContinue"

$script:WindowsUiaResultPath = $ResultPath
$script:WindowsUiaUtf8NoBom = New-Object System.Text.UTF8Encoding -ArgumentList $false
try {
  [Console]::OutputEncoding = $script:WindowsUiaUtf8NoBom
  [Console]::InputEncoding = [System.Text.Encoding]::UTF8
} catch {}

function Write-Result($obj) {
  $json = $obj | ConvertTo-Json -Depth 40 -Compress
  if (-not [string]::IsNullOrWhiteSpace($script:WindowsUiaResultPath)) {
    $resultDirectory = [System.IO.Path]::GetDirectoryName($script:WindowsUiaResultPath)
    if ([string]::IsNullOrWhiteSpace($resultDirectory)) {
      $resultDirectory = [System.IO.Directory]::GetCurrentDirectory()
    }
    $resultFileName = [System.IO.Path]::GetFileName($script:WindowsUiaResultPath)
    $tempResultPath = [System.IO.Path]::Combine(
      $resultDirectory,
      "$resultFileName.tmp.$PID.$([System.Guid]::NewGuid().ToString('N'))"
    )
    try {
      [System.IO.File]::WriteAllText($tempResultPath, $json, $script:WindowsUiaUtf8NoBom)
      [System.IO.File]::Move($tempResultPath, $script:WindowsUiaResultPath)
    } catch {
      try {
        if (-not [string]::IsNullOrWhiteSpace($tempResultPath) -and [System.IO.File]::Exists($tempResultPath)) {
          [System.IO.File]::Delete($tempResultPath)
        }
      } catch {}
      throw
    }
    return
  }
  [Console]::Out.Write($json)
}

function Safe-Number($value) {
  if ($null -eq $value) { return $null }
  try {
    $number = [double]$value
  } catch {
    return $null
  }
  if ([double]::IsNaN($number) -or [double]::IsInfinity($number)) { return $null }
  return $number
}

function Bounds-Of($el) {
  $r = $el.Current.BoundingRectangle
  return @{
    x = Safe-Number $r.Left
    y = Safe-Number $r.Top
    width = Safe-Number $r.Width
    height = Safe-Number $r.Height
  }
}

function Bounds-AreUsable($bounds) {
  if ($null -eq $bounds) { return $false }
  foreach ($propertyName in @("x", "y", "width", "height")) {
    $value = $bounds.$propertyName
    if ($null -eq $value) { return $false }
    try {
      $number = [double]$value
    } catch {
      return $false
    }
    if ([double]::IsNaN($number) -or [double]::IsInfinity($number)) { return $false }
  }
  return $true
}

function Pattern-Names($el) {
  $names = @()
  $defs = @(
    @{ name = "InvokePattern"; pattern = [System.Windows.Automation.InvokePattern]::Pattern },
    @{ name = "ValuePattern"; pattern = [System.Windows.Automation.ValuePattern]::Pattern },
    @{ name = "ScrollPattern"; pattern = [System.Windows.Automation.ScrollPattern]::Pattern },
    @{ name = "SelectionItemPattern"; pattern = [System.Windows.Automation.SelectionItemPattern]::Pattern },
    @{ name = "TogglePattern"; pattern = [System.Windows.Automation.TogglePattern]::Pattern },
    @{ name = "ExpandCollapsePattern"; pattern = [System.Windows.Automation.ExpandCollapsePattern]::Pattern }
  )
  foreach ($def in $defs) {
    $out = $null
    if ($el.TryGetCurrentPattern($def.pattern, [ref]$out)) { $names += $def.name }
  }
  return $names
}

function Capture-Element($el) {
  try {
    Add-Type -AssemblyName System.Drawing
    $r = $el.Current.BoundingRectangle
    if ($r.Width -lt 1 -or $r.Height -lt 1) { return $null }
    $sourceW = [int]([Math]::Max(1, [Math]::Round($r.Width)))
    $sourceH = [int]([Math]::Max(1, [Math]::Round($r.Height)))
    $scale = [Math]::Min(1.0, [Math]::Min(1568.0 / [double]$sourceW, 1568.0 / [double]$sourceH))
    $w = [int]([Math]::Max(1, [Math]::Round($sourceW * $scale)))
    $h = [int]([Math]::Max(1, [Math]::Round($sourceH * $scale)))
    $source = New-Object System.Drawing.Bitmap($sourceW, $sourceH)
    $sourceGraphics = [System.Drawing.Graphics]::FromImage($source)
    $sourceGraphics.CopyFromScreen([int]$r.Left, [int]$r.Top, 0, 0, $source.Size)
    $bmp = New-Object System.Drawing.Bitmap($w, $h)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $g.DrawImage($source, 0, 0, $w, $h)
    $ms = New-Object System.IO.MemoryStream
    $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
    $sourceGraphics.Dispose()
    $source.Dispose()
    $g.Dispose()
    $bmp.Dispose()
    return @{
      data = [Convert]::ToBase64String($ms.ToArray())
      mimeType = "image/png"
      width = $w
      height = $h
      scaleFactor = $scale
      screenBounds = Bounds-Of $el
    }
  } catch {
    return $null
  }
}

function Walk-Elements($root) {
  $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
  $queue = New-Object System.Collections.Queue
  $queue.Enqueue($root)
  $out = @()
  while ($queue.Count -gt 0 -and $out.Count -lt 400) {
    $el = $queue.Dequeue()
    $idx = $out.Count
    $value = $null
    $vp = $null
    if ($el.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {
      try { $value = $vp.Current.Value } catch {}
    }
    $out += [pscustomobject]@{
      elementId = "uia:$idx"
      role = $el.Current.ControlType.ProgrammaticName
      label = $el.Current.Name
      value = $value
      enabled = [bool]$el.Current.IsEnabled
      bounds = Bounds-Of $el
      patterns = Pattern-Names $el
      nativeWindowHandle = [int]$el.Current.NativeWindowHandle
      automationId = $el.Current.AutomationId
    }
    $child = $walker.GetFirstChild($el)
    while ($null -ne $child) {
      $queue.Enqueue($child)
      $child = $walker.GetNextSibling($child)
    }
  }
  return $out
}

function Find-Window($target) {
  $root = [System.Windows.Automation.AutomationElement]::RootElement
  if ($target.windowId) {
    $cond = New-Object System.Windows.Automation.PropertyCondition(
      [System.Windows.Automation.AutomationElement]::NativeWindowHandleProperty,
      [int]$target.windowId
    )
    $found = $root.FindFirst([System.Windows.Automation.TreeScope]::Children, $cond)
    if ($null -ne $found) { return $found }
  }
  if ($target.processId) {
    $cond = New-Object System.Windows.Automation.PropertyCondition(
      [System.Windows.Automation.AutomationElement]::ProcessIdProperty,
      [int]$target.processId
    )
    $found = $root.FindFirst([System.Windows.Automation.TreeScope]::Children, $cond)
    if ($null -ne $found) { return $found }
  }
  if ($target.appName) {
    $wins = $root.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)
    foreach ($win in $wins) {
      $name = $win.Current.Name
      if ($null -eq $name) { $name = "" }
      if ($name -like ("*" + $target.appName + "*")) { return $win }
    }
  }
  return $null
}

function Find-Element-By-Id($window, $elementId) {
  $indexText = ([string]$elementId).Replace("uia:", "")
  $index = 0
  if (-not [int]::TryParse($indexText, [ref]$index)) { return $null }
  $elements = Walk-Elements $window
  if ($index -lt 0 -or $index -ge $elements.Count) { return $null }

  $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
  $queue = New-Object System.Collections.Queue
  $queue.Enqueue($window)
  $i = 0
  while ($queue.Count -gt 0 -and $i -le $index) {
    $el = $queue.Dequeue()
    if ($i -eq $index) { return $el }
    $i += 1
    $child = $walker.GetFirstChild($el)
    while ($null -ne $child) {
      $queue.Enqueue($child)
      $child = $walker.GetNextSibling($child)
    }
  }
  return $null
}

function Test-Element-Matches-Snapshot($el, $snapshot) {
  if ($null -eq $snapshot) {
    return @{ ok = $false; reason = "missing-snapshot-element" }
  }
  $role = ""
  $label = ""
  $automationId = ""
  $nativeWindowHandle = 0
  try { $role = [string]$el.Current.ControlType.ProgrammaticName } catch {}
  try { $label = [string]$el.Current.Name } catch {}
  try { $automationId = [string]$el.Current.AutomationId } catch {}
  try { $nativeWindowHandle = [int]$el.Current.NativeWindowHandle } catch {}

  if ($snapshot.role -and ([string]$snapshot.role) -ne $role) {
    return @{ ok = $false; reason = "role-mismatch"; expected = $snapshot.role; actual = $role }
  }
  if ($snapshot.automationId -and ([string]$snapshot.automationId) -ne $automationId) {
    return @{ ok = $false; reason = "automation-id-mismatch"; expected = $snapshot.automationId; actual = $automationId }
  }
  if ($snapshot.label -and ([string]$snapshot.label) -ne $label) {
    return @{ ok = $false; reason = "label-mismatch"; expected = $snapshot.label; actual = $label }
  }
  if ($snapshot.nativeWindowHandle -and ([int]$snapshot.nativeWindowHandle) -ne 0 -and ([int]$snapshot.nativeWindowHandle) -ne $nativeWindowHandle) {
    return @{ ok = $false; reason = "native-window-handle-mismatch"; expected = $snapshot.nativeWindowHandle; actual = $nativeWindowHandle }
  }

  $hasStableText = ($snapshot.automationId -or $snapshot.label)
  if (-not $hasStableText -and $snapshot.bounds) {
    $current = Bounds-Of $el
    if (-not (Bounds-AreUsable $snapshot.bounds) -or -not (Bounds-AreUsable $current)) {
      return @{ ok = $false; reason = "bounds-unavailable"; expected = $snapshot.bounds; actual = $current }
    }
    $expectedCenterX = [double]$snapshot.bounds.x + ([double]$snapshot.bounds.width / 2.0)
    $expectedCenterY = [double]$snapshot.bounds.y + ([double]$snapshot.bounds.height / 2.0)
    $currentCenterX = [double]$current.x + ([double]$current.width / 2.0)
    $currentCenterY = [double]$current.y + ([double]$current.height / 2.0)
    $distance = [Math]::Sqrt([Math]::Pow($expectedCenterX - $currentCenterX, 2) + [Math]::Pow($expectedCenterY - $currentCenterY, 2))
    $tolerance = [Math]::Max(48.0, [Math]::Max([double]$snapshot.bounds.width, [double]$snapshot.bounds.height) * 0.75)
    if ($distance -gt $tolerance) {
      return @{ ok = $false; reason = "bounds-mismatch"; expected = $snapshot.bounds; actual = $current }
    }
  }

  return @{ ok = $true }
}

function List-Apps() {
  $root = [System.Windows.Automation.AutomationElement]::RootElement
  $wins = $root.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)
  $items = @()
  foreach ($win in $wins) {
    $processId = [int]$win.Current.ProcessId
    $name = $win.Current.Name
    $handle = [int]$win.Current.NativeWindowHandle
    if ($processId -le 0 -or $handle -le 0) { continue }
    $items += [pscustomobject]@{
      appId = "pid:$processId"
      name = $name
      processId = $processId
      windows = @([pscustomobject]@{
        windowId = "$handle"
        title = $name
        bounds = Bounds-Of $win
      })
    }
  }
  return $items
}

function Invoke-Element($el) {
  $p = $null
  if ($el.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$p)) { $p.Invoke(); return "InvokePattern" }
  if ($el.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$p)) { $p.Select(); return "SelectionItemPattern" }
  if ($el.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$p)) { $p.Toggle(); return "TogglePattern" }
  if ($el.TryGetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern, [ref]$p)) { $p.Expand(); return "ExpandCollapsePattern" }
  throw "Element does not support an invokable UIA pattern."
}

function Set-Element-Value($el, $text) {
  $p = $null
  if ($el.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$p)) {
    $p.SetValue([string]$text)
    return "ValuePattern"
  }
  throw "Element does not support ValuePattern."
}

function Scroll-Element($el, $direction, $amount) {
  $p = $null
  if (-not $el.TryGetCurrentPattern([System.Windows.Automation.ScrollPattern]::Pattern, [ref]$p)) {
    throw "Element does not support ScrollPattern."
  }
  if ($direction -eq "down") { $p.ScrollVertical([System.Windows.Automation.ScrollAmount]::LargeIncrement) }
  elseif ($direction -eq "up") { $p.ScrollVertical([System.Windows.Automation.ScrollAmount]::LargeDecrement) }
  elseif ($direction -eq "right") { $p.ScrollHorizontal([System.Windows.Automation.ScrollAmount]::LargeIncrement) }
  elseif ($direction -eq "left") { $p.ScrollHorizontal([System.Windows.Automation.ScrollAmount]::LargeDecrement) }
  else { throw "Unsupported scroll direction." }
  return "ScrollPattern"
}

function Window-Point($window, $x, $y, $snapshotDisplay) {
  $r = $window.Current.BoundingRectangle
  $scale = 1.0
  if ($snapshotDisplay -and $snapshotDisplay.scaleFactor) {
    $scale = [double]$snapshotDisplay.scaleFactor
    if ($scale -le 0) { $scale = 1.0 }
  }
  return @{
    x = [int]([Math]::Round($r.Left + ([double]$x / $scale)))
    y = [int]([Math]::Round($r.Top + ([double]$y / $scale)))
  }
}

function Window-Center($window) {
  $r = $window.Current.BoundingRectangle
  return @{
    x = [int]([Math]::Round($r.Left + ($r.Width / 2)))
    y = [int]([Math]::Round($r.Top + ($r.Height / 2)))
  }
}

function Element-Center($el) {
  $r = $el.Current.BoundingRectangle
  return @{
    x = [int]([Math]::Round($r.Left + ($r.Width / 2)))
    y = [int]([Math]::Round($r.Top + ($r.Height / 2)))
  }
}

function Foreground-Required($message, $details) {
  return @{
    ok = $false
    errorCode = "ACTION_REQUIRES_FOREGROUND"
    message = $message
    details = $details
  }
}

function Stale-Snapshot-Result($action, $match) {
  return @{
    ok = $false
    errorCode = "STALE_SNAPSHOT"
    message = "Element no longer matches the latest UIA snapshot. Refresh app state before retrying."
    details = @{
      action = $action.type
      elementId = $action.elementId
      snapshotId = $action.snapshotId
      reason = $match.reason
      expected = $match.expected
      actual = $match.actual
    }
  }
}

try {
  Add-Type -AssemblyName UIAutomationClient
  Add-Type -AssemblyName UIAutomationTypes
  if (-not [string]::IsNullOrWhiteSpace($RequestPath)) {
    $inputJson = [System.IO.File]::ReadAllText($RequestPath, [System.Text.Encoding]::UTF8)
  } else {
    $inputJson = [Console]::In.ReadToEnd()
  }
  if ([string]::IsNullOrWhiteSpace($inputJson)) { throw "Missing helper request JSON." }
  $req = $inputJson | ConvertFrom-Json

  if ($req.command -eq "status") {
    Write-Result @{ ok = $true; data = @{ available = $true; permissions = @() } }
    exit 0
  }

  if ($req.command -eq "list_apps") {
    Write-Result @{ ok = $true; data = @{ apps = @(List-Apps) } }
    exit 0
  }

  $window = Find-Window $req.target
  if ($null -eq $window) {
    Write-Result @{ ok = $false; errorCode = "TARGET_NOT_FOUND"; message = "Window not found." }
    exit 0
  }

  if ($req.command -eq "get_app_state") {
    $elements = Walk-Elements $window
    $capture = Capture-Element $window
    if ($null -eq $capture) {
      Write-Result @{ ok = $false; errorCode = "PROVIDER_CRASHED"; message = "Unable to capture target window screenshot." }
      exit 0
    }
    $windowBounds = Bounds-Of $window
    Write-Result @{ ok = $true; data = @{
      appId = if ($req.target.appId) { $req.target.appId } else { "pid:" + $window.Current.ProcessId }
      windowId = "" + $window.Current.NativeWindowHandle
      screenshot = $capture
      display = @{
        x = 0
        y = 0
        width = $capture.width
        height = $capture.height
        scaleFactor = $capture.scaleFactor
        screenBounds = $windowBounds
      }
      elements = @($elements)
      providerState = @{
        processId = [int]$window.Current.ProcessId
        windowId = [int]$window.Current.NativeWindowHandle
        appName = $window.Current.Name
        windowBounds = $windowBounds
      }
    } }
    exit 0
  }

  if ($req.command -eq "perform_action") {
    if ($req.action.type -eq "stop") {
      Write-Result @{ ok = $true; data = @{ ok = $true; action = "stop" } }
      exit 0
    }
    if ($req.action.type -eq "click_point") {
      $pt = Window-Point $window $req.action.x $req.action.y $req.action.snapshotDisplay
      Write-Result (Foreground-Required "Windows UIA is configured for background-only control; click_point would require foreground input." @{
        action = "click_point"
        x = $pt.x
        y = $pt.y
      })
      exit 0
    }
    if ($req.action.type -eq "double_click" -and -not $req.action.elementId) {
      $pt = Window-Point $window $req.action.x $req.action.y $req.action.snapshotDisplay
      Write-Result (Foreground-Required "Windows UIA is configured for background-only control; double_click would require foreground input." @{
        action = "double_click"
        x = $pt.x
        y = $pt.y
      })
      exit 0
    }
    if ($req.action.type -eq "drag") {
      $from = Window-Point $window $req.action.fromX $req.action.fromY $req.action.snapshotDisplay
      $to = Window-Point $window $req.action.toX $req.action.toY $req.action.snapshotDisplay
      Write-Result (Foreground-Required "Windows UIA is configured for background-only control; drag would require foreground input." @{
        action = "drag"
        from = $from
        to = $to
      })
      exit 0
    }
    if ($req.action.type -eq "press_key") {
      Write-Result (Foreground-Required "Windows UIA is configured for background-only control; press_key would require foreground input." @{
        action = "press_key"
        key = $req.action.key
      })
      exit 0
    }
    if ($req.action.type -eq "type_text" -and -not $req.action.elementId) {
      Write-Result (Foreground-Required "Windows UIA is configured for background-only control; type_text without an element would require foreground input." @{
        action = "type_text"
        textLength = ([string]$req.action.text).Length
      })
      exit 0
    }
    if ($req.action.type -eq "scroll" -and -not $req.action.elementId) {
      if ($req.action.x -ne $null -and $req.action.y -ne $null) {
        $pt = Window-Point $window $req.action.x $req.action.y $req.action.snapshotDisplay
      } else {
        $pt = Window-Center $window
      }
      Write-Result (Foreground-Required "Windows UIA is configured for background-only control; scroll without an element would require foreground input." @{
        action = "scroll"
        x = $pt.x
        y = $pt.y
        direction = $req.action.direction
      })
      exit 0
    }

    $el = Find-Element-By-Id $window $req.action.elementId
    if ($null -eq $el) {
      Write-Result @{ ok = $false; errorCode = "TARGET_NOT_FOUND"; message = "Element not found." }
      exit 0
    }

    $match = Test-Element-Matches-Snapshot $el $req.action.snapshotElement
    if (-not $match.ok) {
      Write-Result (Stale-Snapshot-Result $req.action $match)
      exit 0
    }

    if ($req.action.type -eq "click_element") {
      try {
        $pattern = Invoke-Element $el
        Write-Result @{ ok = $true; data = @{ ok = $true; mode = "background"; pattern = $pattern } }
      } catch {
        Write-Result (Foreground-Required "Element does not expose a UIA invoke pattern, and foreground input is disabled." @{
          elementId = $req.action.elementId
          bounds = Bounds-Of $el
        })
      }
      exit 0
    }
    if ($req.action.type -eq "double_click") {
      $pt = Element-Center $el
      Write-Result (Foreground-Required "Windows UIA is configured for background-only control; double_click would require foreground input." @{
        action = "double_click"
        elementId = $req.action.elementId
        x = $pt.x
        y = $pt.y
      })
      exit 0
    }
    if ($req.action.type -eq "type_text") {
      try {
        $pattern = Set-Element-Value $el $req.action.text
        Write-Result @{ ok = $true; data = @{ ok = $true; mode = "background"; pattern = $pattern } }
      } catch {
        Write-Result (Foreground-Required "Element does not expose ValuePattern, and foreground text input is disabled." @{
          elementId = $req.action.elementId
          bounds = Bounds-Of $el
        })
      }
      exit 0
    }
    if ($req.action.type -eq "scroll") {
      try {
        $pattern = Scroll-Element $el $req.action.direction $req.action.amount
        Write-Result @{ ok = $true; data = @{ ok = $true; mode = "background"; pattern = $pattern } }
      } catch {
        Write-Result (Foreground-Required "Element does not expose ScrollPattern, and foreground wheel input is disabled." @{
          suggestedAction = "scroll"
          elementId = $req.action.elementId
          bounds = Bounds-Of $el
        })
      }
      exit 0
    }
  }

  Write-Result @{ ok = $false; errorCode = "CAPABILITY_UNSUPPORTED"; message = "Unsupported helper command." }
  exit 0
} catch {
  Write-Result @{ ok = $false; errorCode = "PROVIDER_CRASHED"; message = $_.Exception.Message }
  exit 0
}
"""


DEFAULT_MAX_RESULT_BYTES = 32 * 1024 * 1024
RESULT_PREVIEW_BYTES = 2048

COMMON_WINDOWS_APP_ALIASES = {
    "记事本": "notepad.exe",
    "notepad": "notepad.exe",
    "资源管理器": "explorer.exe",
    "文件资源管理器": "explorer.exe",
    "explorer": "explorer.exe",
    "画图": "mspaint.exe",
    "mspaint": "mspaint.exe",
    "计算器": "calc.exe",
    "calc": "calc.exe",
    "命令提示符": "cmd.exe",
    "cmd": "cmd.exe",
    "powershell": "powershell.exe",
    "power shell": "powershell.exe",
    "注册表编辑器": "regedit.exe",
    "任务管理器": "taskmgr.exe",
    "taskmgr": "taskmgr.exe",
}

ROLE_HINT_ALIASES = {
    "edit": ("edit", "document"),
    "textbox": ("edit", "document"),
    "text_box": ("edit", "document"),
    "input": ("edit", "document"),
    "inputbox": ("edit", "document"),
    "input_box": ("edit", "document"),
    "document": ("document", "edit"),
    "text": ("text", "edit", "document"),
}


class ComputerUseError(RuntimeError):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        self.code = code
        self.details = details or {}
        super().__init__(message)


def _default_powershell_command() -> str:
    system_root = os.environ.get("SystemRoot") or r"C:\Windows"
    return os.path.join(system_root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")


def _default_helper_dir() -> str:
    return os.path.join(tempfile.gettempdir(), "worksurface-smart-chat", "windows-uia")


def _script_hash(script: str) -> str:
    return hashlib.sha256(script.encode("utf-8")).hexdigest()


def _text_preview(value: Any, limit: int = 4000) -> str:
    text = str(value or "")
    if len(text) <= limit:
        return text
    return f"{text[:limit]}...[truncated {len(text) - limit} chars]"


def _decode_preview_bytes(buffer: bytes) -> str:
    return buffer.decode("utf-8", errors="ignore").replace("\x00", "")


def _read_file_segment(file_path: str, start: int, length: int) -> str:
    if length <= 0:
        return ""
    with open(file_path, "rb") as file:
        file.seek(max(0, start))
        return _decode_preview_bytes(file.read(length))


def _result_text_preview(result_text: str, result_size: int) -> dict[str, Any]:
    text = str(result_text or "")
    if len(text.encode("utf-8")) <= RESULT_PREVIEW_BYTES * 2:
        return {
            "resultHeadPreview": text,
            "resultTailPreview": text,
        }
    return {
        "resultHeadPreview": _text_preview(text[:RESULT_PREVIEW_BYTES], RESULT_PREVIEW_BYTES),
        "resultTailPreview": _text_preview(text[-RESULT_PREVIEW_BYTES:], RESULT_PREVIEW_BYTES),
        "resultTruncated": True,
        "resultSize": result_size,
    }


def _result_file_diagnostics(result_path: str | None, result_text: str | None = None) -> dict[str, Any]:
    try:
        size = os.path.getsize(result_path) if result_path else None
    except Exception:
        size = None
    if size is None and result_text is not None:
        size = len(str(result_text).encode("utf-8"))
    base = {"resultPath": result_path, "resultSize": size}
    if not result_path or size is None:
        return base
    if result_text is not None:
        return {**base, **_result_text_preview(result_text, size)}
    try:
        head_length = min(RESULT_PREVIEW_BYTES, size)
        tail_length = min(RESULT_PREVIEW_BYTES, size)
        tail_start = max(0, size - tail_length)
        return {
            **base,
            "resultHeadPreview": _read_file_segment(result_path, 0, head_length),
            "resultTailPreview": _read_file_segment(result_path, tail_start, tail_length),
            "resultTruncated": size > RESULT_PREVIEW_BYTES * 2,
        }
    except Exception as exc:
        return {
            **base,
            "resultPreviewReadError": str(exc),
        }


def _helper_diagnostics(provider_id: str, stdout: bytes | None, stderr: bytes | None, result_info: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "providerId": provider_id,
        "stdoutPreview": _text_preview((stdout or b"").decode("utf-8", errors="ignore")),
        "stderrPreview": _text_preview((stderr or b"").decode("utf-8", errors="ignore")),
        **(result_info or {}),
    }


class WindowsComputerUse:
    def __init__(
        self,
        *,
        provider_id: str = "windows:uia",
        powershell_command: str | None = None,
        helper_dir: str | None = None,
        timeout_ms: int = 30000,
        max_result_bytes: int = DEFAULT_MAX_RESULT_BYTES,
    ) -> None:
        self.provider_id = provider_id
        self.powershell_command = powershell_command or _default_powershell_command()
        self.helper_dir = helper_dir or _default_helper_dir()
        self.timeout_ms = timeout_ms
        self.max_result_bytes = max_result_bytes
        self._helper_path: str | None = None

    async def get_status(self) -> dict[str, Any]:
        if os.name != "nt":
            return {"providerId": self.provider_id, "available": False, "reason": "unsupported-platform"}
        try:
            data = await self._run_helper({"command": "status"})
            return {
                "providerId": self.provider_id,
                "available": data.get("available", True),
                "permissions": data.get("permissions", []),
            }
        except ComputerUseError as exc:
            return {
                "providerId": self.provider_id,
                "available": False,
                "reason": exc.code,
                "error": str(exc),
                "details": exc.details,
            }

    async def list_apps(self) -> list[dict[str, Any]]:
        data = await self._run_helper({"command": "list_apps"})
        apps = data.get("apps")
        return apps if isinstance(apps, list) else []

    async def get_app_state(self, target: dict[str, Any]) -> dict[str, Any]:
        return await self._run_helper({"command": "get_app_state", "target": target})

    async def perform_action(self, target: dict[str, Any], action: dict[str, Any]) -> dict[str, Any]:
        return await self._run_helper({"command": "perform_action", "target": target, "action": action})

    async def open_app(
        self,
        app_ref: Any,
        *,
        wait_after_launch: float = 1.2,
        resolve_retries: int = 6,
        retry_delay: float = 0.8,
    ) -> dict[str, Any]:
        app_text = str(app_ref or "").strip()
        if not app_text:
            raise ComputerUseError("TARGET_NOT_FOUND", "未指定要打开的应用。")
        launch_target = self._resolve_launch_target(app_text)
        try:
            if os.path.exists(launch_target):
                os.startfile(launch_target)  # type: ignore[attr-defined]
            else:
                process = await asyncio.create_subprocess_exec(
                    "cmd.exe",
                    "/c",
                    "start",
                    "",
                    launch_target,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await process.wait()
        except Exception as exc:
            raise ComputerUseError("PROVIDER_CRASHED", f"启动应用失败：{exc}", {"app": app_text, "launch_target": launch_target}) from exc

        if wait_after_launch > 0:
            await asyncio.sleep(wait_after_launch)

        last_error: ComputerUseError | None = None
        for _ in range(max(1, resolve_retries)):
            try:
                target = await self.resolve_target(app_text)
                return {"ok": True, "app": app_text, "launchTarget": launch_target, "target": target}
            except ComputerUseError as exc:
                last_error = exc
                await asyncio.sleep(max(0.1, retry_delay))

        return {
            "ok": True,
            "app": app_text,
            "launchTarget": launch_target,
            "target": None,
            "warning": str(last_error) if last_error else "应用已尝试启动，但暂未定位到窗口。",
        }

    async def resolve_target(self, target_ref: Any, *, fallback_target: dict[str, Any] | None = None) -> dict[str, Any]:
        normalized_fallback = self._normalize_target(fallback_target) if isinstance(fallback_target, dict) else None
        if target_ref is None or (isinstance(target_ref, str) and not target_ref.strip()):
            if normalized_fallback:
                return normalized_fallback
            raise ComputerUseError("TARGET_NOT_FOUND", "未指定目标窗口。")

        if isinstance(target_ref, dict):
            normalized = self._normalize_target(target_ref)
            if normalized:
                return normalized
            if normalized_fallback:
                return normalized_fallback
            raise ComputerUseError("TARGET_NOT_FOUND", "目标窗口参数无效。")

        target_text = str(target_ref).strip()
        if target_text.startswith("pid:"):
            try:
                pid = int(target_text.split(":", 1)[1])
                return {"appId": f"pid:{pid}", "processId": pid}
            except Exception:
                pass
        if target_text.isdigit():
            return {"windowId": int(target_text)}

        apps = await self.list_apps()
        lowered = target_text.lower()

        def score(app: dict[str, Any]) -> tuple[int, int]:
            name = str(app.get("name") or "").strip()
            app_id = str(app.get("appId") or "").strip()
            title = str(((app.get("windows") or [{}])[0] or {}).get("title") or "").strip()
            haystacks = [name.lower(), app_id.lower(), title.lower()]
            if lowered in haystacks:
                return (0, len(name or title or app_id))
            if any(lowered in item for item in haystacks if item):
                return (1, len(name or title or app_id))
            return (9, 999999)

        matches = sorted((app for app in apps if score(app)[0] < 9), key=score)
        if not matches:
            raise ComputerUseError("TARGET_NOT_FOUND", f"没有找到与“{target_text}”匹配的已打开窗口。", {"target": target_text})
        return self._normalize_target(matches[0])

    def find_snapshot_element(self, snapshot: dict[str, Any] | None, element_id: str) -> dict[str, Any] | None:
        if not snapshot or not element_id:
            return None
        for item in snapshot.get("elements") or []:
            if str(item.get("elementId") or "") == str(element_id):
                return deepcopy(item)
        return None

    def find_snapshot_elements(
        self,
        snapshot: dict[str, Any] | None,
        *,
        match_text: str = "",
        role_hint: str = "",
        max_results: int = 10,
    ) -> list[dict[str, Any]]:
        if not snapshot or not isinstance(snapshot.get("elements"), list):
            return []
        text = str(match_text or "").strip().lower()
        role_terms = self._expand_role_terms(role_hint)
        scored: list[tuple[tuple[int, int, int], dict[str, Any]]] = []
        for item in snapshot.get("elements") or []:
            if not isinstance(item, dict):
                continue
            item_role = str(item.get("role") or "").strip().lower()
            if role_terms and not any(term in item_role for term in role_terms):
                continue
            label = str(item.get("label") or "").strip()
            value = str(item.get("value") or "").strip()
            automation_id = str(item.get("automationId") or "").strip()
            haystacks = [label.lower(), value.lower(), automation_id.lower(), item_role]
            if text:
                if text in haystacks:
                    rank = (0, len(label or value or automation_id), len(item.get("patterns") or []))
                elif any(text in hay for hay in haystacks if hay):
                    rank = (1, len(label or value or automation_id), len(item.get("patterns") or []))
                else:
                    continue
            else:
                rank = (2, len(label or value or automation_id), len(item.get("patterns") or []))
            scored.append((rank, deepcopy(item)))
        scored.sort(key=lambda pair: pair[0])
        return [item for _, item in scored[: max(1, max_results)]]

    def resolve_snapshot_element(
        self,
        snapshot: dict[str, Any] | None,
        *,
        element_id: str = "",
        match_text: str = "",
        role_hint: str = "",
    ) -> dict[str, Any]:
        if element_id:
            matched = self.find_snapshot_element(snapshot, element_id)
            if matched:
                return matched
            raise ComputerUseError("TARGET_NOT_FOUND", f"未找到元素：{element_id}", {"element_id": element_id})
        matches = self.find_snapshot_elements(snapshot, match_text=match_text, role_hint=role_hint, max_results=5)
        if not matches:
            raise ComputerUseError(
                "TARGET_NOT_FOUND",
                f"未找到匹配元素：{match_text or role_hint or '未指定'}",
                {"match_text": match_text, "role_hint": role_hint},
            )
        return matches[0]

    def _expand_role_terms(self, role_hint: str) -> tuple[str, ...]:
        normalized = str(role_hint or "").strip().lower().replace(" ", "_")
        if not normalized:
            return ()
        aliases = ROLE_HINT_ALIASES.get(normalized)
        if aliases:
            return aliases
        variants: list[str] = []
        for candidate in (normalized, normalized.replace("_", ""), normalized.replace("_", ".")):
            if candidate and candidate not in variants:
                variants.append(candidate)
        return tuple(variants)

    def _normalize_target(self, target: dict[str, Any] | None) -> dict[str, Any]:
        if not isinstance(target, dict):
            return {}
        process_id = target.get("processId")
        if process_id is None:
            process_id = target.get("pid")
        app_id = target.get("appId")
        if not app_id and process_id is not None:
            try:
                app_id = f"pid:{int(process_id)}"
            except Exception:
                app_id = None
        window_id = target.get("windowId")
        app_name = target.get("appName") or target.get("name")
        normalized: dict[str, Any] = {}
        if app_id:
            normalized["appId"] = str(app_id)
        try:
            if process_id is not None:
                normalized["processId"] = int(process_id)
        except Exception:
            pass
        try:
            if window_id is not None:
                normalized["windowId"] = int(window_id)
        except Exception:
            pass
        if app_name:
            normalized["appName"] = str(app_name)
        return normalized

    def _resolve_launch_target(self, app_text: str) -> str:
        normalized = str(app_text or "").strip()
        if not normalized:
            raise ComputerUseError("TARGET_NOT_FOUND", "未指定要打开的应用。")
        alias_target = COMMON_WINDOWS_APP_ALIASES.get(normalized.lower()) or COMMON_WINDOWS_APP_ALIASES.get(normalized)
        if alias_target:
            return alias_target
        if os.path.isabs(normalized) or os.path.exists(normalized):
            return normalized
        which = shutil.which(normalized)
        if which:
            return which
        if not normalized.lower().endswith(".exe"):
            exe_variant = f"{normalized}.exe"
            which_exe = shutil.which(exe_variant)
            if which_exe:
                return which_exe
            return exe_variant
        return normalized

    async def _run_helper(self, payload: dict[str, Any]) -> dict[str, Any]:
        if os.name != "nt":
            raise ComputerUseError("PROVIDER_UNAVAILABLE", "Windows UIA 仅支持 Windows 环境。")

        helper_path = self._ensure_helper_file()
        os.makedirs(self.helper_dir, exist_ok=True)
        request_path = os.path.join(self.helper_dir, f"windows-uia-request-{uuid.uuid4().hex}.json")
        result_path = os.path.join(self.helper_dir, f"windows-uia-result-{uuid.uuid4().hex}.json")
        stdout = b""
        stderr = b""
        try:
            try:
                with open(request_path, "w", encoding="utf-8") as file:
                    json.dump(payload, file, ensure_ascii=False)
            except Exception as exc:
                raise ComputerUseError("PROVIDER_CRASHED", f"Windows UIA helper 请求文件写入失败: {exc}", {"providerId": self.provider_id}) from exc

            try:
                process = await asyncio.create_subprocess_exec(
                    self.powershell_command,
                    "-NoLogo",
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    helper_path,
                    "-RequestPath",
                    request_path,
                    "-ResultPath",
                    result_path,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
            except Exception as exc:
                raise ComputerUseError("PROVIDER_CRASHED", f"Windows UIA helper 启动失败: {exc}", {"providerId": self.provider_id}) from exc

            try:
                stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=self.timeout_ms / 1000)
            except asyncio.TimeoutError as exc:
                try:
                    process.kill()
                except Exception:
                    pass
                raise ComputerUseError("PROVIDER_CRASHED", f"Windows UIA helper 执行超时（{self.timeout_ms}ms）。", {"providerId": self.provider_id}) from exc

            if (process.returncode or 0) != 0:
                stderr_text = (stderr or b"").decode("utf-8", errors="ignore").strip()
                stdout_text = (stdout or b"").decode("utf-8", errors="ignore").strip()
                raise ComputerUseError(
                    "PROVIDER_CRASHED",
                    stderr_text or stdout_text or f"Windows UIA helper 退出码异常：{process.returncode}",
                    {
                        "exitCode": process.returncode,
                        **_helper_diagnostics(self.provider_id, stdout, stderr),
                    },
                )

            if not os.path.exists(result_path):
                raise ComputerUseError(
                    "PROVIDER_CRASHED",
                    "Windows UIA helper 未生成结果文件。",
                    _helper_diagnostics(self.provider_id, stdout, stderr, _result_file_diagnostics(result_path)),
                )

            if os.path.getsize(result_path) > self.max_result_bytes:
                raise ComputerUseError(
                    "PROVIDER_CRASHED",
                    "Windows UIA helper 结果过大。",
                    {
                        "maxResultBytes": self.max_result_bytes,
                        **_helper_diagnostics(self.provider_id, stdout, stderr, _result_file_diagnostics(result_path)),
                    },
                )

            try:
                with open(result_path, "r", encoding="utf-8") as file:
                    raw = file.read().strip()
            except Exception as exc:
                raise ComputerUseError(
                    "PROVIDER_CRASHED",
                    "Windows UIA helper 结果文件读取失败。",
                    _helper_diagnostics(self.provider_id, stdout, stderr, _result_file_diagnostics(result_path)),
                ) from exc

            try:
                parsed = json.loads(raw or "{}")
            except Exception as exc:
                raise ComputerUseError(
                    "PROVIDER_CRASHED",
                    "Windows UIA helper 返回了无效 JSON。",
                    _helper_diagnostics(self.provider_id, stdout, stderr, _result_file_diagnostics(result_path, raw)),
                ) from exc

            if not parsed.get("ok", False):
                raise ComputerUseError(
                    str(parsed.get("errorCode") or "PROVIDER_CRASHED"),
                    str(parsed.get("message") or "Windows UIA helper 调用失败。"),
                    parsed.get("details") if isinstance(parsed.get("details"), dict) else {},
                )
            data = parsed.get("data")
            return data if isinstance(data, dict) else {}
        finally:
            for path in (request_path, result_path):
                try:
                    if os.path.exists(path):
                        os.remove(path)
                except Exception:
                    pass

    def _ensure_helper_file(self) -> str:
        if self._helper_path and os.path.exists(self._helper_path):
            return self._helper_path
        os.makedirs(self.helper_dir, exist_ok=True)
        file_hash = _script_hash(WINDOWS_UIA_HELPER_SCRIPT)[:16]
        helper_path = os.path.join(self.helper_dir, f"windows-uia-helper-{file_hash}.ps1")
        existing = None
        if os.path.exists(helper_path):
            try:
                with open(helper_path, "r", encoding="utf-8") as file:
                    existing = file.read()
            except Exception:
                existing = None
        if existing != WINDOWS_UIA_HELPER_SCRIPT:
            with open(helper_path, "w", encoding="utf-8", newline="\n") as file:
                file.write(WINDOWS_UIA_HELPER_SCRIPT)
        self._helper_path = helper_path
        return helper_path
