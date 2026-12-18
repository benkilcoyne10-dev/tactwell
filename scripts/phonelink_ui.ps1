<#
.SYNOPSIS
Basil's hands on Phone Link (basil/telephony.py): call a number, text one, look up a contact, or say whether a call
is on.

.DESCRIPTION
This uses Windows UI Automation on Phone Link's own window (process PhoneExperienceHost). It was worked out against
Phone Link 1.26101.119.0 on this PC on Nov 29, 2026. It never clicks at screen positions.

* call: the Calls tab's dialpad. It presses Backspace until Call goes grey, types the digits with real key presses
  (pressing the keypad buttons through UI Automation drops digits), and presses Call only when the dialer shows
  exactly the number. Like a text, this needs this PC unlocked. US numbers only.
* text: the Messages tab, then New message. Phone Link accepts a recipient only from real key presses, so the digits
  and Enter are typed into the To box once the To box has focus. The text goes into the message box through UI
  Automation. Send is pressed only when there's exactly one recipient, it's the number typed, the box holds exactly
  the approved text, and Send is enabled. This needs this PC unlocked: Phone Link comes to the front for a moment.
* texts: the Messages tab's conversation list, read only (sender, last message, time). Nothing is opened or sent.
* lookup: the Calls tab's contact search. It returns {name, number, label} for each contact that matches.
* incall: whether a call is on, meaning Phone Link shows a button that ends one.
* inspect: Phone Link's buttons, boxes and tabs with their AutomationIds. It shows no message or contact text.

The number comes only in BASIL_PHONELINK_NUMBER, the text in BASIL_PHONELINK_TEXT, and the name to look up in
BASIL_PHONELINK_QUERY. None of them goes on the command line.

-DryRun stops right before Call or Send, then clears what it entered.

Prints one line of JSON: {"ok": true|false, "action": "...", "why": "...", "dry_run": bool, ...}.
#>
param(
    [ValidateSet('call', 'text', 'texts', 'lookup', 'incall', 'inspect', 'audio')]
    [string]$Action = 'inspect',
    [int]$TimeoutS = 20,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
# Basil reads the answer as UTF-8; the console's own code page would garble a name with an accent
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }

$script:Pressed = $false  # Call or Send has been pressed: a later error can't say it didn't go
function Write-Result([bool]$Ok, [string]$Why, [hashtable]$Extra = @{}) {
    $out = [ordered]@{ ok = $Ok; action = $Action; why = $Why; dry_run = [bool]$DryRun }
    foreach ($k in $Extra.Keys) { $out[$k] = $Extra[$k] }
    [pscustomobject]$out | ConvertTo-Json -Compress -Depth 5
    exit 0
}

try {
    Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Windows.Forms
} catch {
    Write-Result $false ("Windows UI Automation isn't available: " + $_.Exception.Message)
}
$AE = [System.Windows.Automation.AutomationElement]
$Scope = [System.Windows.Automation.TreeScope]
$CT = [System.Windows.Automation.ControlType]
$InvokeP = [System.Windows.Automation.InvokePattern]::Pattern
$ValueP = [System.Windows.Automation.ValuePattern]::Pattern
$SelectP = [System.Windows.Automation.SelectionItemPattern]::Pattern
$WindowP = [System.Windows.Automation.WindowPattern]::Pattern
$Started = Get-Date

function Get-PhoneLinkWindows {
    $isWindow = New-Object System.Windows.Automation.PropertyCondition($AE::ControlTypeProperty, $CT::Window)
    $found = @()
    foreach ($w in $AE::RootElement.FindAll($Scope::Children, $isWindow)) {
        $proc = ''
        try { $proc = (Get-Process -Id $w.Current.ProcessId -ErrorAction Stop).ProcessName } catch { }
        if ($proc -eq 'PhoneExperienceHost' -or [string]$w.Current.Name -eq 'Phone Link') { $found += $w }
    }
    return ,$found
}

function Get-MainWindow {
    # Phone Link's main window: the one with the Messages tab. Opened when it isn't.
    for ($i = 0; $i -lt 2; $i++) {
        $deadline = (Get-Date).AddSeconds(12)
        while ((Get-Date) -lt $deadline) {
            foreach ($w in (Get-PhoneLinkWindows)) {
                if (Find-In $w 'MessagingNodeAutomationId') { return $w }
            }
            if ($i -eq 0) { break }
            Start-Sleep -Milliseconds 500
        }
        if ($i -eq 0) { Start-Process 'shell:AppsFolder\Microsoft.YourPhone_8wekyb3d8bbwe!App' }
    }
    return $null
}

function Find-In($Root, [string]$Id) {
    $cond = New-Object System.Windows.Automation.PropertyCondition($AE::AutomationIdProperty, $Id)
    return $Root.FindFirst($Scope::Descendants, $cond)
}

function Find-AllIn($Root, [string]$Id) {
    $cond = New-Object System.Windows.Automation.PropertyCondition($AE::AutomationIdProperty, $Id)
    return @($Root.FindAll($Scope::Descendants, $cond))
}

function Find-Named($Root, [string]$Name) {
    $cond = New-Object System.Windows.Automation.PropertyCondition($AE::NameProperty, $Name)
    return $Root.FindFirst($Scope::Descendants, $cond)
}

function Wait-For([scriptblock]$Get, [int]$Ms = 8000) {
    $deadline = (Get-Date).AddMilliseconds($Ms)
    do {
        $hit = & $Get
        if ($null -ne $hit) { return $hit }
        Start-Sleep -Milliseconds 250
    } while ((Get-Date) -lt $deadline)
    return $null
}

function Show-Window($Win) {
    # maximized: a narrow Phone Link hides the dialpad, the contact search or New message behind each other
    try {
        $wp = $Win.GetCurrentPattern($WindowP)
        if ($wp.Current.WindowVisualState -ne [System.Windows.Automation.WindowVisualState]::Maximized) {
            $wp.SetWindowVisualState([System.Windows.Automation.WindowVisualState]::Maximized)
            Start-Sleep -Milliseconds 900
        }
    } catch { }
}

function Select-Tab($Win, [string]$Id) {
    $tab = Wait-For { Find-In $Win $Id } 6000
    if ($null -eq $tab) { Write-Result $false "Phone Link has no $Id tab" }
    $tab.GetCurrentPattern($SelectP).Select()
    Start-Sleep -Milliseconds 900
}

function Press($Element) { $Element.GetCurrentPattern($InvokeP).Invoke() }

function Open-Calls($Win) {
    # The Calls tab can show as selected while the Messages page stays up; leaving and coming back draws it
    Select-Tab $Win 'CallingNodeAutomationId'
    $drawn = { foreach ($id in 'ButtonCall', 'CallHistory', 'DialerPaneErrorTitle', 'ShowDialPaneButton') { $hit = Find-In $Win $id; if ($hit) { return $hit } } }
    if ($null -eq (Wait-For $drawn 2500)) {
        Select-Tab $Win 'MediaNodeAutomationId'
        Select-Tab $Win 'CallingNodeAutomationId'
        Wait-For $drawn 5000 | Out-Null
    }
}

function Show-Pane([scriptblock]$Get, $Win, [string]$SwitchId) {
    # a narrow Phone Link shows the dialpad or the call history, never both; $SwitchId is the button to the other one
    $hit = Wait-For $Get 2500
    if ($null -ne $hit) { return $hit }
    $switch = Find-In $Win $SwitchId
    if ($switch) { Press $switch }
    return (Wait-For $Get 6000)
}

function Get-NationalDigits {
    $raw = [string]$env:BASIL_PHONELINK_NUMBER
    $digits = $raw -replace '\D', ''
    if ($raw.StartsWith('+1') -and $digits.Length -eq 11) { return $digits.Substring(1) }
    if (-not $raw.StartsWith('+') -and $digits.Length -eq 10) { return $digits }
    Write-Result $false 'Phone Link can only dial US numbers so far (10 digits after +1).'
}

function Clear-Dialpad($Win) {
    for ($i = 0; $i -lt 30; $i++) {
        $call = Find-In $Win 'ButtonCall'
        if ($null -eq $call -or -not $call.Current.IsEnabled) { return $true }
        Press (Find-In $Win 'ButtonBackspace')
        Start-Sleep -Milliseconds 70
    }
    return -not (Find-In $Win 'ButtonCall').Current.IsEnabled
}

function Get-Recipients($Win) {
    return @(Find-AllIn $Win 'RemoveButton' | Where-Object { [string]$_.Current.Name -like 'Remove recipient*' })
}

function Clear-Compose($Win) {
    $box = Find-In $Win 'InputTextBox'
    if ($box) { try { $box.GetCurrentPattern($ValueP).SetValue('') } catch { } }
    foreach ($chip in (Get-Recipients $Win)) { try { Press $chip; Start-Sleep -Milliseconds 300 } catch { } }
}

function Get-ButtonNames {
    $names = @()
    $isButton = New-Object System.Windows.Automation.PropertyCondition($AE::ControlTypeProperty, $CT::Button)
    foreach ($w in (Get-PhoneLinkWindows)) {
        foreach ($b in $w.FindAll($Scope::Descendants, $isButton)) {
            $n = [string]$b.Current.Name
            $id = [string]$b.Current.AutomationId
            if ($n -or $id) { $names += ($n + $(if ($id) { " [$id]" } else { '' })) }
        }
    }
    return ,@($names | Select-Object -Unique | Select-Object -First 60)
}

function Get-EndCallButton {
    $isButton = New-Object System.Windows.Automation.PropertyCondition($AE::ControlTypeProperty, $CT::Button)
    foreach ($w in (Get-PhoneLinkWindows)) {
        foreach ($b in $w.FindAll($Scope::Descendants, $isButton)) {
            $label = [string]$b.Current.Name + ' ' + [string]$b.Current.AutomationId
            if ($label -match '(?i)end ?call|hang ?up|endcall|hangup' -and $b.Current.IsEnabled) { return $b }
        }
    }
    return $null
}

function Get-BluetoothSound {
    # Bluetooth speakers and headsets connected to this PC now, by name. The phone itself (service 111f) isn't one.
    try {
        return @(Get-PnpDevice -Class AudioEndpoint -PresentOnly -ErrorAction Stop | Where-Object {
                $parent = [string](Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName 'DEVPKEY_Device_Parent' -ErrorAction SilentlyContinue).Data
                $parent -match '^BTH' -and $parent -notmatch '(?i)\{0000111f-'
            } | ForEach-Object { if ($_.FriendlyName -match '\((.+)\)$') { $Matches[1] } else { $_.FriendlyName } } | Select-Object -Unique)
    } catch { return @() }
}

function Get-HeadsetAdvice {
    $names = @(Get-BluetoothSound)
    $step = if ($names) { "Connected over Bluetooth now: $($names -join ', '). Switch it off, then ask again." }
            else { "No Bluetooth speaker or headset is connected now: press Try again on Phone Link's Calls tab, then ask again." }
    return "Phone Link says calls using Bluetooth headsets are not supported. $step"
}

function Get-CallBlock($Win) {
    # why Phone Link can't call, in its own words on the Calls tab, or '' (the speakerphone was connected over
    # Bluetooth as well as USB, then the phone's own Bluetooth link dropped)
    $why = @()
    $banner = Find-In $Win 'AudioDeviceBanner'
    if ($null -ne $banner -and [string]$banner.Current.Name -match '(?i)not supported') { $why += Get-HeadsetAdvice }
    $title = Find-In $Win 'DialerPaneErrorTitle'
    if ($null -ne $title) {
        $more = Find-In $Win 'DialerPaneErrorDescription'
        $why += ('Phone Link says: ' + [string]$title.Current.Name + '. ' + $(if ($more) { [string]$more.Current.Name }))
    }
    return ($why -join ' ')
}

function Get-CommDevices {
    # Windows' default communications speaker and mic (where Phone Link puts a call), through the Core Audio API
    if (-not ('BasilCommAudio' -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
[ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IBasilDeviceEnumerator {
    int EnumAudioEndpoints();
    [PreserveSig] int GetDefaultAudioEndpoint(int dataFlow, int role, out IBasilDevice device);
}
[ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IBasilDevice {
    int Activate();
    [PreserveSig] int OpenPropertyStore(int access, out IBasilPropertyStore store);
}
[ComImport, Guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IBasilPropertyStore {
    int GetCount();
    int GetAt();
    [PreserveSig] int GetValue(ref BasilPropertyKey key, out BasilPropVariant value);
}
[StructLayout(LayoutKind.Sequential)]
struct BasilPropertyKey { public Guid fmtid; public int pid; }
[StructLayout(LayoutKind.Explicit, Size = 24)]
struct BasilPropVariant { [FieldOffset(0)] public short vt; [FieldOffset(8)] public IntPtr p; }
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")]
class BasilDeviceEnumerator { }
public static class BasilCommAudio {
    public static string Name(int flow) {
        try {
            var e = (IBasilDeviceEnumerator)(new BasilDeviceEnumerator());
            IBasilDevice d;
            if (e.GetDefaultAudioEndpoint(flow, 2, out d) != 0 || d == null) return "";
            IBasilPropertyStore s;
            if (d.OpenPropertyStore(0, out s) != 0 || s == null) return "";
            var k = new BasilPropertyKey { fmtid = new Guid("a45c254e-df1c-4efd-8020-67d146a850e0"), pid = 14 };
            BasilPropVariant v;
            if (s.GetValue(ref k, out v) != 0) return "";
            return v.vt == 31 ? Marshal.PtrToStringUni(v.p) : "";
        } catch { return ""; }
    }
}
'@
    }
    return @{ speaker = [BasilCommAudio]::Name(0); mic = [BasilCommAudio]::Name(1) }
}

try {
    switch ($Action) {
        'audio' {
            $dev = Get-CommDevices
            $warning = ''
            try {
                # reads what's already on screen: never opens, switches or raises Phone Link (a game may be in front)
                foreach ($w in (Get-PhoneLinkWindows)) { if (-not $warning) { $warning = Get-CallBlock $w } }
            } catch { }  # no answer from Phone Link here: the call itself checks again
            Write-Result ([bool]$dev.speaker) 'Windows communications devices' @{ speaker = $dev.speaker; mic = $dev.mic; warning = $warning }
        }

        'incall' {
            $end = Get-EndCallButton
            if ($end) { Write-Result $true 'a call is on' @{ button = [string]$end.Current.Name } }
            Write-Result $false 'no call on'
        }

        'inspect' {
            $seen = @()
            $keep = @($CT::Button, $CT::Edit, $CT::TabItem, $CT::MenuItem, $CT::ToggleButton, $CT::Hyperlink)
            foreach ($w in (Get-PhoneLinkWindows)) {
                $seen += ('window: ' + [string]$w.Current.Name)
                foreach ($e in $w.FindAll($Scope::Descendants, [System.Windows.Automation.Condition]::TrueCondition)) {
                    $t = $e.Current.ControlType
                    if ($keep -notcontains $t) { continue }
                    $n = [string]$e.Current.Name
                    if ($n.Length -gt 60) { $n = $n.Substring(0, 60) + '...' }
                    $seen += ('{0}: {1} [{2}]' -f $t.ProgrammaticName.Replace('ControlType.', '').ToLower(), $n, $e.Current.AutomationId)
                }
            }
            Write-Result ($seen.Count -gt 0) ('{0} Phone Link window(s)' -f @(Get-PhoneLinkWindows).Count) @{ saw = @($seen | Select-Object -Unique | Select-Object -First 120) }
        }

        'texts' {
            # read-only: the Messages tab's conversation list, as the names Phone Link gives each row. Nothing is
            # clicked, opened or typed, so nothing is marked read and nothing can be sent.
            $win = Get-MainWindow
            if ($null -eq $win) { Write-Result $false "Phone Link didn't open" }
            Show-Window $win
            Select-Tab $win 'MessagingNodeAutomationId'
            $isItem = New-Object System.Windows.Automation.PropertyCondition($AE::ControlTypeProperty, $CT::ListItem)
            $rows = Wait-For { $r = @($win.FindAll($Scope::Descendants, $isItem) | ForEach-Object { [string]$_.Current.Name } | Where-Object { $_ }); if ($r.Count -gt 0) { ,$r } } 6000
            $rows = @($rows | Where-Object { $null -ne $_ } | Select-Object -First 25)
            Write-Result $true ('{0} conversation(s)' -f $rows.Count) @{ items = $rows }
        }

        'lookup' {
            # one or more search words, best first ("pat|mom|mother"): stops at the first that finds anyone
            $terms = @(([string]$env:BASIL_PHONELINK_QUERY) -split '\|' | ForEach-Object { $_.Trim() } | Where-Object { $_ })
            if ($terms.Count -eq 0) { Write-Result $false 'no name to look up' }
            $win = Get-MainWindow
            if ($null -eq $win) { Write-Result $false "Phone Link didn't open" }
            Show-Window $win
            Open-Calls $win
            $box = Show-Pane { Find-Named $win 'Search contacts' } $win 'ShowCallHistoryButton'
            if ($null -eq $box) { Write-Result $false "Phone Link's contact search isn't there" }
            $isItem = New-Object System.Windows.Automation.PropertyCondition($AE::ControlTypeProperty, $CT::ListItem)
            # a contact result reads "Sam. +1 555 555 0170. Mobile." (call history reads "Sam, Outgoing, ...")
            $pattern = '^(?<name>[^,]+?)\.\s+(?<num>\+?[\d\s\-\(\)\.]{7,}?)\s*\.\s*(?<label>[A-Za-z][A-Za-z ]*)\.?\s*$'
            $found = [ordered]@{}
            $hitTerm = ''
            foreach ($term in $terms) {
                $box.GetCurrentPattern($ValueP).SetValue($term)
                Start-Sleep -Milliseconds 1500
                foreach ($item in $win.FindAll($Scope::Descendants, $isItem)) {
                    $m = [regex]::Match([string]$item.Current.Name, $pattern)
                    if (-not $m.Success) { continue }
                    $digits = $m.Groups['num'].Value -replace '\D', ''
                    if ($digits.Length -lt 7) { continue }
                    $number = if ($m.Groups['num'].Value.Trim().StartsWith('+')) { '+' + $digits } else { $digits }
                    if (-not $found.Contains($number)) {
                        $found[$number] = [ordered]@{ name = $m.Groups['name'].Value.Trim(); number = $number; label = $m.Groups['label'].Value.Trim().ToLower() }
                    }
                }
                # every term is searched: a hit on only "Sam's Mom" must not hide the person Basil knows by the relation
                if ($found.Count -gt 0 -and -not $hitTerm) { $hitTerm = $term }
            }
            $box.GetCurrentPattern($ValueP).SetValue('')
            Write-Result ($found.Count -gt 0) ('{0} contact number(s)' -f $found.Count) @{ term = $hitTerm; contacts = @($found.Values) }
        }

        'call' {
            $digits = Get-NationalDigits
            $win = Get-MainWindow
            if ($null -eq $win) { Write-Result $false "Phone Link didn't open" }
            Show-Window $win
            Open-Calls $win
            $pad = Show-Pane { Find-In $win 'ButtonCall' } $win 'ShowDialPaneButton'
            $blocked = Get-CallBlock $win
            if ($blocked) { Write-Result $false $blocked }
            if ($null -eq $pad) { Write-Result $false "Phone Link's dialpad isn't there" @{ saw = (Get-ButtonNames) } }
            if (-not (Clear-Dialpad $win)) { Write-Result $false "couldn't clear Phone Link's dialpad" }
            # Real key presses: Pressing the keypad through UI Automation drops digits, so Call could be pressed on a
            # wrong number. Typed keys show every digit.
            foreach ($try in 1..3) {  # coming forward can take a moment when another window is in front
                try { $win.SetFocus() } catch { }
                try { (Find-In $win 'Button0').SetFocus() } catch { }
                Start-Sleep -Milliseconds 600
                if ($AE::FocusedElement.Current.ProcessId -eq $win.Current.ProcessId) { break }
            }
            foreach ($d in $digits.ToCharArray()) {
                $focus = $AE::FocusedElement
                if ($focus.Current.ProcessId -ne $win.Current.ProcessId -or [string]$focus.Current.AutomationId -notmatch '^Button') {
                    Clear-Dialpad $win | Out-Null
                    Write-Result $false "Phone Link couldn't take the keyboard (is this PC locked, or something else in front?), so nothing was dialed"
                }
                [System.Windows.Forms.SendKeys]::SendWait([string]$d)
                Start-Sleep -Milliseconds 120
            }
            # Call is pressed only when the dialer shows exactly this number
            $shows = { $t = Find-In $win 'AccumulatorTextBlock'; if ($t) { ([string]$t.Current.Name) -replace '[\s\(\)\-\.\u200E\u200F]', '' } else { '' } }
            $right = Wait-For { $s = & $shows; if ($s -eq $digits -or $s -eq ('1' + $digits) -or $s -eq ('+1' + $digits)) { $s } } 4000
            $call = Find-In $win 'ButtonCall'
            if ($null -eq $right -or $null -eq $call -or -not $call.Current.IsEnabled) {
                $got = ((& $shows) -replace '\D', '').Length
                Clear-Dialpad $win | Out-Null
                Write-Result $false "Phone Link's dialer didn't show the whole number ($got of $($digits.Length) digits), so Call wasn't pressed" @{ saw = (Get-ButtonNames) }
            }
            if ($DryRun) {
                $cleared = Clear-Dialpad $win
                Write-Result $true 'dialed, the dialer shows the number, Call is on (not pressed: dry run)' @{ cleared = $cleared }
            }
            $script:Pressed = $true
            Press $call
            $end = Wait-For { Get-EndCallButton } 6000
            # Call was pressed, the number stayed on the dialpad and the phone never dialed. A call that
            # starts takes the number off the dialpad (Backspace goes with it).
            if (-not $end -and (Find-In $win 'ButtonBackspace')) {
                Write-Result $false 'Call was pressed, but the number stayed on Phone Link''s dialpad, so the phone most likely never dialed. It may be waiting on your phone for you to choose which number to call from (Google Voice or your carrier). Check your phone before asking again' @{ call_window = $false; saw = (Get-ButtonNames) }
            }
            Write-Result $true 'pressed Call' @{ call_window = [bool]$end; saw = (Get-ButtonNames) }
        }

        'text' {
            $digits = Get-NationalDigits
            $text = [string]$env:BASIL_PHONELINK_TEXT
            if (-not $text) { Write-Result $false 'no text to send' }
            $win = Get-MainWindow
            if ($null -eq $win) { Write-Result $false "Phone Link didn't open" }
            Show-Window $win
            Select-Tab $win 'MessagingNodeAutomationId'
            $new = Wait-For { Find-In $win 'NewMessageButton' } 6000
            if ($null -eq $new) { Write-Result $false "Phone Link has no New message button" }
            Press $new
            $to = Wait-For { Find-Named $win 'To' } 6000
            if ($null -eq $to) { Write-Result $false "Phone Link's new message has no To box" }
            Clear-Compose $win
            $to.GetCurrentPattern($ValueP).SetValue('')
            $to.SetFocus()
            Start-Sleep -Milliseconds 400
            if ([string]$AE::FocusedElement.Current.Name -ne 'To') {
                Write-Result $false "Phone Link couldn't take the keyboard (is this PC locked?), so nothing was typed"
            }
            [System.Windows.Forms.SendKeys]::SendWait($digits)
            Start-Sleep -Milliseconds 500
            # the digits must have landed in the To box before Enter goes anywhere
            $typed = ([string]$to.GetCurrentPattern($ValueP).Current.Value) -replace '\D', ''
            if ($typed -ne $digits -or [string]$AE::FocusedElement.Current.Name -ne 'To') {
                try { $to.GetCurrentPattern($ValueP).SetValue('') } catch { }
                Write-Result $false "the number didn't land in Phone Link's To box, so Enter wasn't pressed"
            }
            [System.Windows.Forms.SendKeys]::SendWait('{ENTER}')
            $chips = Wait-For { $c = Get-Recipients $win; if ($c.Count -ge 1) { ,$c } else { $null } } 4000
            $chips = @($chips | Where-Object { $null -ne $_ })
            if ($chips.Count -ne 1) { Clear-Compose $win; Write-Result $false ('Phone Link took {0} recipients, not one' -f $chips.Count) }
            # "Remove recipient (555) 555-0100 - 1 of 1", or the contact's name when the number is in his contacts
            $chipName = [string]$chips[0].Current.Name
            $label = ($chipName -replace '^Remove recipient\s*', '') -replace '\s+-\s+\d+\s+of\s+\d+\s*$', ''
            $labelDigits = $label -replace '\D', ''
            if ($labelDigits.Length -ge 7 -and -not $labelDigits.EndsWith($digits.Substring($digits.Length - 7))) {
                Clear-Compose $win
                Write-Result $false "the recipient Phone Link took isn't the number Basil typed"
            }
            $box = Wait-For { Find-In $win 'InputTextBox' } 4000
            if ($null -eq $box) { Clear-Compose $win; Write-Result $false "Phone Link's message box isn't there" }
            $boxName = [string]$box.Current.Name  # "Send a message, New conversation with (555) 555-0100."
            $box.GetCurrentPattern($ValueP).SetValue($text)
            Start-Sleep -Milliseconds 500
            if ([string]$box.GetCurrentPattern($ValueP).Current.Value -ne $text) {
                Clear-Compose $win
                Write-Result $false "the message box doesn't hold exactly the approved text"
            }
            $send = Find-In $win 'SendMessageButton'
            if ($null -eq $send -or -not $send.Current.IsEnabled) { Clear-Compose $win; Write-Result $false "Send didn't turn on" }
            # last look before Send: a click in Phone Link meanwhile could have switched the conversation
            # Phone Link hides the recipient chip once the message is typed; the box's name still names the conversation
            $others = @(Get-Recipients $win | Where-Object { [string]$_.Current.Name -ne $chipName })
            $held = Find-In $win 'InputTextBox'
            if ($others.Count -gt 0 -or $null -eq $held -or [string]$held.Current.Name -ne $boxName -or
                [string]$held.GetCurrentPattern($ValueP).Current.Value -ne $text) {
                Clear-Compose $win
                Write-Result $false "Phone Link's recipient or text changed before Send, so nothing was sent"
            }
            if ($DryRun) {
                Clear-Compose $win
                Write-Result $true 'ready to send (not pressed: dry run)' @{ recipient = $label; cleared = ((Get-Recipients $win).Count -eq 0) }
            }
            $script:Pressed = $true
            Press $send
            Start-Sleep -Milliseconds 1500
            $after = Find-In $win 'InputTextBox'
            if ($after -and [string]$after.GetCurrentPattern($ValueP).Current.Value -eq $text) {
                Write-Result $false 'Send was pressed but the text is still in the box' @{ recipient = $label }
            }
            Write-Result $true 'sent' @{ recipient = $label }
        }
    }
} catch {
    Write-Result $false ('Phone Link automation failed: ' + $_.Exception.Message) @{ unsure = [bool]$script:Pressed }
}
