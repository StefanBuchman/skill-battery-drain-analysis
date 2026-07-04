#!/usr/bin/env python3
"""
Analyze collected pmset logs for overnight battery drain.

Reads the work directory produced by collect.sh and emits a single JSON blob
(to --out, default <workdir>/analysis.json) with everything build_report.py
needs: the detected window, battery delta, wake census, reason taxonomy,
awake-time accounting, wake requesters, settings audit, battery health, and a
suggested verdict.

Window detection is a heuristic (see detect_window). It can be wrong when the
night is ambiguous — multiple long sleeps, or the machine sat on AC. In that
case the JSON sets window.ambiguous=true and lists candidates so the caller can
confirm the window with the user and re-run with --start/--end.

Usage:
  analyze.py [--workdir DIR] [--start 'YYYY-MM-DD HH:MM:SS'] [--end ...] [--out FILE]
"""
import re, json, sys, argparse, os
from datetime import datetime, timedelta
from collections import Counter, defaultdict

TS = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) [+-]\d{4}\s+(.*)$')
CHARGE = re.compile(r'Charge:\s*(\d+)%')
SECS = re.compile(r'(\d+)\s+secs\s*$')
MIN_OVERNIGHT_H = 3.0     # a "night" must be at least this long
USER_WAKE_HINTS = ('lid', 'UserActivity', 'HID', 'PowerButton', 'multi-touch')


def parse_line(line):
    """Return (dt, type_token, message) or None. type_token separates the pmset
    column ('Sleep','DarkWake','Wake','Wake Requests',...) from the message so
    'Wake Requests'/'WakeDetails' can never be miscounted as a full 'Wake'."""
    m = TS.match(line.rstrip('\n'))
    if not m:
        return None
    dt = datetime.strptime(m.group(1), '%Y-%m-%d %H:%M:%S')
    rest = m.group(2)
    parts = rest.split('\t', 1)
    head = parts[0].strip()
    msg = parts[1].strip() if len(parts) > 1 else head
    # type token = leading words of head before the long space gap
    tm = re.match(r'([A-Za-z][A-Za-z ]*?)(?:\s{2,}|$)', head)
    typ = tm.group(1).strip() if tm else head
    return dt, typ, msg


def load_events(path):
    ev = []
    with open(path, errors='replace') as f:
        for line in f:
            p = parse_line(line)
            if p:
                ev.append(p)
    return ev


def is_user_wake(typ, msg):
    return typ == 'Wake' and any(h in msg for h in USER_WAKE_HINTS)


MAX_OVERNIGHT_H = 20.0     # a single night's closed-lid sleep shouldn't exceed this
LOOKBACK_H = 48.0          # only consider nights that ended in the last ~2 days


def detect_window(events, now):
    """Find the *most recent* overnight sleep: a sleep-dominated stretch bounded
    by two user wakes (or by 'now' if the machine is still closed), of plausible
    overnight length, that ended recently. We deliberately pick the most recent
    qualifying night rather than the longest gap ever — a week-long gap between
    lid-opens is not 'last night'."""
    user_wakes = sorted(dt for (dt, typ, msg) in events if is_user_wake(typ, msg))
    sleeps = sorted(dt for (dt, typ, msg) in events
                    if typ == 'Sleep' and 'Entering Sleep state' in msg)
    if not sleeps:
        return None

    # A user wake only bounds a night if the machine then stayed awake a while.
    # A momentary full-wake (a notification, or a quick lid open+close that
    # produces a Clamshell Sleep seconds later) is part of the sleep period, not
    # a real session boundary — otherwise it wrongly splits the night in two.
    SUSTAINED_S = 180

    def sustained(w):
        nxt = next((s for s in sleeps if s > w), None)
        return nxt is None or (nxt - w).total_seconds() >= SUSTAINED_S

    recent = [d for d in user_wakes if d >= now - timedelta(hours=LOOKBACK_H)]
    uw = [d for d in recent if sustained(d)]
    if recent and recent[-1] not in uw:
        uw.append(recent[-1])   # always keep the morning pickup as an end
    bounds = uw + [now]  # trailing 'now' captures a still-asleep machine
    cands = []
    for i in range(1, len(bounds)):
        a, b = bounds[i - 1], bounds[i]
        after = [s for s in sleeps if a < s < b]
        if not after:
            continue  # no sleep between these wakes => machine was in use
        start = after[0]
        dur = (b - start).total_seconds() / 3600.0
        recent = (now - b).total_seconds() <= 26 * 3600
        if MIN_OVERNIGHT_H <= dur <= MAX_OVERNIGHT_H and recent:
            cands.append((start, b, dur))
    if not cands:
        # machine may still be asleep with no recent user wake: last sleep -> now
        start = sleeps[-1]
        dur = (now - start).total_seconds() / 3600.0
        if dur >= 1.0:
            cands = [(start, now, dur)]
        else:
            return None
    cands.sort(key=lambda c: c[1])          # by end time
    best = cands[-1]                        # most recent night
    # Ambiguous only if another candidate competes for the *same* morning
    # (end within 12h of best) with a materially different start.
    competing = [c for c in cands[:-1]
                 if abs((c[1] - best[1]).total_seconds()) <= 12 * 3600
                 and abs((c[0] - best[0]).total_seconds()) > 1800]
    return {
        'start': best[0], 'end': best[1], 'hours': best[2],
        'ambiguous': len(competing) > 0,
        'candidates': [{'start': c[0].isoformat(), 'end': c[1].isoformat(),
                        'hours': round(c[2], 2)} for c in cands[-4:]],
    }


def analyze(workdir, start=None, end=None):
    swpath = os.path.join(workdir, 'pmset_sleepwake.txt')
    events = load_events(swpath)
    if not events:
        raise SystemExit(f"No parseable events in {swpath} — did collect.sh run?")
    now = events[-1][0]  # last log timestamp ~ "now"

    if start and end:
        win = {'start': start, 'end': end,
               'hours': (end - start).total_seconds()/3600.0,
               'ambiguous': False, 'candidates': [], 'source': 'explicit'}
    else:
        win = detect_window(events, now)
        if not win:
            raise SystemExit("Could not detect an overnight sleep window; "
                             "pass --start/--end explicitly.")
        win['source'] = 'auto'
    W0, W1 = win['start'], win['end']

    # --- walk events inside the window ---
    sleeps, darkwakes, fullwakes = [], [], []
    charge_pts = []
    for (dt, typ, msg) in events:
        if dt < W0 or dt > W1:
            continue
        cm = CHARGE.search(msg)
        c = int(cm.group(1)) if cm else None
        if c is not None:
            charge_pts.append((dt, c))
        if typ == 'Sleep' and 'Entering Sleep state' in msg:
            rm = re.search(r"due to '([^']+)'", msg)
            sleeps.append((dt, rm.group(1) if rm else '?', c))
        elif typ == 'DarkWake':
            rm = re.search(r'due to (.*?) Using', msg)
            sm = SECS.search(msg.strip())
            darkwakes.append((dt, rm.group(1).strip() if rm else '?', c,
                              int(sm.group(1)) if sm else None))
        elif typ == 'Wake':
            rm = re.search(r'due to (.*?) Using', msg)
            fullwakes.append((dt, rm.group(1).strip() if rm else msg[:60], c,
                              is_user_wake(typ, msg)))

    # --- charge / battery on-battery check ---
    charges = [c for (_, c) in charge_pts]
    ac_events = sum(1 for (dt, typ, msg) in events
                    if W0 <= dt <= W1 and 'Using AC' in msg)
    on_ac_frac = ac_events / max(1, len(charge_pts))

    # --- taxonomy ---
    def normalize(r):
        if 'E_TKO_TCP_DATA' in r:
            return ('Wi-Fi keepalive — TCP data arrived (E_TKO_TCP_DATA)',
                    'A remote peer sent real TCP payload on an offloaded socket; '
                    'the Wi-Fi chip cannot process it, so it wakes the host.')
        if 'E_TKO_SEQ_NUM_INVALID' in r:
            return ('Wi-Fi keepalive — lost sync (E_TKO_SEQ_NUM_INVALID)',
                    'The TCP KeepAlive Offload lost sequence sync and woke the host '
                    'to re-establish it — typically a flaky link or a reset socket.')
        if 'E_TKO' in r or 'OutboxNotEmpty' in r or 'centauri' in r or 'wifibt' in r:
            return ('Wi-Fi keepalive resync (OutboxNotEmpty, no error flag)',
                    'The Wi-Fi chip handed an offloaded keepalive connection back to '
                    'the CPU to re-service — the core of a TCPKeepAlive wake loop.')
        if 'rtc' in r or 'RTC' in r or 'SleepService' in r or 'Maintenance' in r:
            return ('RTC scheduled maintenance wake',
                    'Timer-driven Power Nap / SleepService housekeeping — normal in '
                    'small numbers.')
        if 'UserActivity' in r:
            return ('UserActivity assertion',
                    'A residual user-activity assertion briefly kept the machine up.')
        if 'lid' in r:
            return ('Lid-open (user)', 'You opened the lid.')
        if 'Notification' in r:
            return ('Notification', 'A local/push notification woke the machine.')
        if 'Bluetooth' in r or 'HID' in r:
            return ('Bluetooth / HID input', 'A paired input device woke the machine.')
        return (r[:58] if r else 'unknown', 'Uncategorised wake reason.')

    tax_count = Counter()
    tax_secs = defaultdict(int)
    tax_expl = {}
    for (dt, r, c, s) in darkwakes:
        name, expl = normalize(r)
        tax_count[name] += 1
        tax_expl[name] = expl
        if s:
            tax_secs[name] += s
    # include user full wake in taxonomy for completeness
    for (dt, r, c, u) in fullwakes:
        name, expl = normalize(r)
        tax_count[name] += 1
        tax_expl[name] = expl

    awake_secs = sum(s for (_, _, _, s) in darkwakes if s)

    # --- wake requesters ---
    req = Counter()
    req_info = {}
    wrpath = os.path.join(workdir, 'pmset_sleepwake.txt')
    for (dt, typ, msg) in events:
        if typ == 'Wake Requests' and W0 <= dt <= W1:
            for m in re.finditer(r'process=([\w.-]+) request=([\w.-]+)(?:[^]]*info="([^"]*)")?', msg):
                key = (m.group(1), m.group(2))
                req[key] += 1
                if m.group(3) and key not in req_info:
                    req_info[key] = m.group(3)

    # --- settings audit ---
    settings = parse_settings(os.path.join(workdir, 'pmset_settings.txt'))
    # --- battery health ---
    health = parse_health(os.path.join(workdir, 'battery_health.txt'),
                          os.path.join(workdir, 'battery_ioreg.txt'))

    # --- charge transitions + bins for the chart ---
    trans = []
    for (dt, c) in charge_pts:
        if not trans or trans[-1][1] != c:
            trans.append((dt, c))
    dur = (W1 - W0).total_seconds()
    BIN = 600
    nb = int(dur // BIN) + 1
    bins = [{'i': i, 'awake_s': 0, 'cnt': 0} for i in range(nb)]
    for (dt, r, c, s) in darkwakes:
        b = int((dt - W0).total_seconds() // BIN)
        if 0 <= b < nb:
            bins[b]['awake_s'] += (s or 5)
            bins[b]['cnt'] += 1

    # --- sleep staircase (deep-sleep descent detection) ---
    staircase = sleep_staircase(events, W0, W1)
    staircase['descent'] = descent_budget(
        raw_battery_settings(os.path.join(workdir, 'pmset_settings.txt')),
        staircase['longest_sleep_s'], charges[0] if charges else None)

    # --- verdict (suggested; caller may refine narrative) ---
    verdict = suggest_verdict(win, charges, darkwakes, fullwakes, awake_secs,
                              settings, health, tax_count)
    if not staircase['reached_deep_sleep'] and verdict['category'].startswith('b'):
        verdict['deep_sleep_note'] = (
            f"The Mac never descended below Deep Idle — longest unbroken sleep was "
            f"{staircase['longest_sleep_min']:.0f} min — so it never reached the "
            f"low-power hibernate step it uses on clean nights. That is the real cost "
            f"of the loop, even when the raw %/hr looks normal.")

    dw_count = len(darkwakes)
    fw_user = [f for f in fullwakes if f[3]]
    out = {
        'generated': now.isoformat(),
        'window': {
            'start': W0.isoformat(), 'end': W1.isoformat(),
            'hours': round(dur/3600.0, 3),
            'ambiguous': win.get('ambiguous', False),
            'candidates': win.get('candidates', []),
            'source': win.get('source', 'auto'),
        },
        'battery': {
            'charge_start': charges[0] if charges else None,
            'charge_end': charges[-1] if charges else None,
            'delta_pp': (charges[0]-charges[-1]) if len(charges) >= 2 else None,
            'pct_per_hr': round((charges[0]-charges[-1])/(dur/3600.0), 2)
                          if len(charges) >= 2 and dur else None,
            'mah_drained': round((charges[0]-charges[-1])/100*health['raw_max_mah'])
                           if len(charges) >= 2 and health.get('raw_max_mah') else None,
            'avg_ma': None,
            'on_ac_fraction': round(on_ac_frac, 2),
        },
        'wakes': {
            'darkwake_count': dw_count,
            'fullwake_count': len(fullwakes),
            'user_wake_count': len(fw_user),
            'per_hour': round(dw_count/(dur/3600.0), 1) if dur else None,
            'awake_secs': awake_secs,
            'awake_min': round(awake_secs/60.0, 1),
            'awake_pct': round(100*awake_secs/dur, 1) if dur else None,
        },
        'taxonomy': [
            {'reason': n, 'count': ct, 'secs': tax_secs.get(n, 0),
             'explanation': tax_expl.get(n, '')}
            for n, ct in tax_count.most_common()
        ],
        'requesters': [
            {'process': p, 'request': r, 'count': ct, 'info': req_info.get((p, r), '')}
            for (p, r), ct in req.most_common(12)
        ],
        'settings': settings,
        'health': health,
        'charge_transitions': [{'t': (dt-W0).total_seconds(), 'iso': dt.strftime('%H:%M'),
                                'pct': c} for (dt, c) in trans],
        'bins': bins,
        'bin_s': BIN,
        'staircase': staircase,
        'verdict': verdict,
    }
    if out['battery']['mah_drained'] and dur:
        out['battery']['avg_ma'] = round(out['battery']['mah_drained']/(dur/3600.0), 1)
    return out


def sleep_staircase(events, W0, W1):
    """Model the Apple sleep 'staircase' and detect whether the Mac descended to
    the deep hibernate step. Apple-silicon Macs sleep in 'Deep Idle' (RAM
    self-refresh, radios in offload) and only descend to Standby/Hibernate
    (RAM written to sleepimage, lowest power) after a stretch of *unbroken*
    sleep. A wake loop keeps resetting that descent timer, so the machine can
    stay stuck on the shallow step all night — drawing more than a clean night
    that reaches hibernate."""
    inwin = [(dt, typ, msg) for (dt, typ, msg) in events if W0 <= dt <= W1]
    wakes = sorted(dt for (dt, typ, msg) in inwin if typ in ('DarkWake', 'Wake'))
    gaps = [(wakes[i+1]-wakes[i]).total_seconds() for i in range(len(wakes)-1)]
    longest = max(gaps) if gaps else 0
    median = sorted(gaps)[len(gaps)//2] if gaps else 0
    over5 = sum(1 for g in gaps if g > 300)
    over30 = sum(1 for g in gaps if g > 1800)
    top_intervals = sorted(gaps, reverse=True)[:5]

    sleeptypes = Counter()
    for (dt, typ, msg) in inwin:
        m = re.search(r"Entering Sleep state due to '([^']+)'", msg)
        if m:
            sleeptypes[m.group(1)] += 1
    fromstate = Counter()
    for (dt, typ, msg) in inwin:
        m = re.search(r"(?:DarkWake|Wake) from ([A-Za-z ]+?) \[", msg)
        if m:
            fromstate[m.group(1).strip()] += 1
    deepidle_wakes = sum(1 for (dt, typ, msg) in inwin if typ == 'DarkWake')
    hib_win = sum(1 for (dt, typ, msg) in inwin
                  if 'Hibernate' in msg and typ in ('Wake', 'DarkWake'))
    hib_log = sum(1 for (dt, typ, msg) in events if 'Wake from Hibernate' in msg)
    reached_deep = hib_win > 0

    stages = [
        {'name': 'Awake', 'sub': 'S0 · full power', 'level': 0,
         'reached': True, 'current': False,
         'detail': 'Normal running state, before and after the sleep window.'},
        {'name': 'Display Sleep', 'sub': 'screen off · SoC active', 'level': 1,
         'reached': True, 'current': False,
         'detail': 'Entered on idle timeout or lid close.'},
        {'name': 'Deep Idle', 'sub': 'Apple-silicon sleep · RAM self-refresh', 'level': 2,
         'reached': True, 'current': not reached_deep,
         'detail': f'{deepidle_wakes:,} DarkWakes occurred here; the longest unbroken '
                   f'sleep was only {longest/60:.0f} min, so the machine kept bouncing '
                   f'on this step.'},
        {'name': 'Standby / Hibernate', 'sub': 'RAM → sleepimage · lowest power', 'level': 3,
         'reached': reached_deep, 'current': reached_deep,
         'detail': ('Reached — the machine wrote its hibernation image and dropped to '
                    'the lowest-power step.') if reached_deep else
                   ('Never reached this night. macOS descends here only after a long '
                    'unbroken sleep; the wake loop reset that timer every few seconds. '
                    'This same Mac does hibernate on clean nights '
                    f'({hib_log} hibernate wakes elsewhere in the log).')},
    ]
    return {
        'stages': stages,
        'deepest_reached': 'Standby / Hibernate' if reached_deep else 'Deep Idle',
        'reached_deep_sleep': reached_deep,
        'longest_sleep_s': round(longest),
        'longest_sleep_min': round(longest/60, 1),
        'median_gap_s': round(median),
        'intervals_over_5min': over5,
        'intervals_over_30min': over30,
        'top_intervals_min': [round(g/60, 1) for g in top_intervals],
        'hibernate_in_window': hib_win,
        'hibernate_in_log': hib_log,
        'sleep_types': [{'type': t, 'count': c} for t, c in sleeptypes.most_common()],
        'from_states': [{'state': s, 'count': c} for s, c in fromstate.most_common()],
    }


def raw_battery_settings(path):
    """Return every key=value in the Battery-power block of `pmset -g custom`."""
    vals = {}
    section = None
    try:
        for line in open(path):
            if line.startswith('Battery Power'):
                section = 'batt'
                continue
            if line.startswith('AC Power'):
                section = 'ac'
                continue
            if section == 'batt':
                m = re.match(r'\s+(\w+)\s+(\S+)', line)
                if m:
                    vals[m.group(1)] = m.group(2)
    except FileNotFoundError:
        pass
    return vals


def descent_budget(raw, longest_s, charge):
    """How much continuous sleep is needed before macOS descends from Deep Idle
    into Standby/Hibernate, and how the longest unbroken sleep this night measured
    up. On Intel the threshold is the real pmset standbydelay (charge-dependent);
    on Apple silicon those keys don't exist, so we use a clearly-labelled estimate
    — the point of the bar is the order-of-magnitude gap, not a precise figure."""
    low, high = raw.get('standbydelaylow'), raw.get('standbydelayhigh')
    thr = raw.get('highstandbythreshold')
    plain = raw.get('standbydelay')
    if low and high and thr:
        t = int(high) if (charge is not None and charge > int(thr)) else int(low)
        which = 'high' if (charge is not None and charge > int(thr)) else 'low'
        src = f"pmset standbydelay{which} = {t//60} min (charge {'>' if which=='high' else '≤'} {thr}%)"
        approx = False
    elif plain:
        t = int(plain)
        src = f"pmset standbydelay = {t//60} min"
        approx = False
    else:
        t = 7200  # ~2 h: commonly-observed Apple-silicon descent on battery
        src = "Apple-silicon estimate (~2 h continuous sleep; not exposed by pmset)"
        approx = True
    return {
        'threshold_s': t, 'threshold_min': round(t/60),
        'threshold_source': src, 'approx': approx,
        'longest_s': round(longest_s), 'longest_min': round(longest_s/60, 1),
        'budget_pct': round(min(100.0, 100.0*longest_s/t), 1) if t else 0,
        'shortfall_min': round(max(0.0, (t-longest_s)/60)),
        'reached': longest_s >= t,
    }


def parse_settings(path):
    """Parse the Battery-power block of `pmset -g custom` and flag drain-promoting keys."""
    vals = raw_battery_settings(path)
    if not vals:
        return []
    audit = [
        ('tcpkeepalive', 'Keeps TCP connections alive in standby via Wi-Fi offload — the switch '
         'that arms a keepalive wake loop. Off disables Find My locate-while-asleep and push over battery.',
         lambda v: v == '1', 'sudo pmset -b tcpkeepalive 0'),
        ('powernap', 'Periodic maintenance wakes for mail/calendar/photos/Spotlight/Time Machine while '
         'asleep. Off means those sync only after you wake the machine.',
         lambda v: v == '1', 'sudo pmset -b powernap 0'),
        ('womp', 'Wake on LAN — a magic packet can wake the machine. Should be 0 on battery.',
         lambda v: v == '1', 'sudo pmset -b womp 0'),
        ('proximitywake', 'Handoff/proximity wake from nearby Apple devices.',
         lambda v: v == '1', 'sudo pmset -b proximitywake 0'),
        ('standby', 'Deep standby; normal to leave on.', lambda v: False, '(leave as-is)'),
        ('hibernatemode', 'Standby image handling. 3 is normal for Apple silicon.',
         lambda v: False, '(leave as-is)'),
        ('ttyskeepawake', 'Prevents sleep while a remote tty session is attached.',
         lambda v: False, '(leave as-is)'),
    ]
    out = []
    for key, note, is_bad, cmd in audit:
        if key in vals:
            out.append({'key': key, 'value': vals[key], 'promotes': bool(is_bad(vals[key])),
                        'cmd': cmd, 'note': note})
    return out


def parse_health(sp_path, ioreg_path):
    h = {'condition': None, 'cycles': None, 'max_cap_pct': None,
         'design_mah': None, 'raw_max_mah': None, 'nominal_mah': None, 'soc': None}
    try:
        for line in open(sp_path):
            if 'Cycle Count' in line:
                m = re.search(r'(\d+)', line); h['cycles'] = int(m.group(1)) if m else None
            elif 'Condition' in line:
                h['condition'] = line.split(':', 1)[1].strip()
            elif 'Maximum Capacity' in line:
                m = re.search(r'(\d+)%', line); h['max_cap_pct'] = int(m.group(1)) if m else None
            elif 'State of Charge' in line:
                m = re.search(r'(\d+)', line); h['soc'] = int(m.group(1)) if m else None
    except FileNotFoundError:
        pass
    try:
        for line in open(ioreg_path):
            m = re.search(r'"(\w+)"\s*=\s*(\d+)', line)
            if not m:
                continue
            k, v = m.group(1), int(m.group(2))
            if k == 'DesignCapacity':
                h['design_mah'] = v
            elif k == 'AppleRawMaxCapacity':
                h['raw_max_mah'] = v
            elif k == 'NominalChargeCapacity':
                h['nominal_mah'] = v
            elif k == 'CycleCount' and not h['cycles']:
                h['cycles'] = v
    except FileNotFoundError:
        pass
    if h['raw_max_mah'] and h['design_mah']:
        h['pct_of_design'] = round(100*h['raw_max_mah']/h['design_mah'], 1)
    else:
        h['pct_of_design'] = None
    h['degraded'] = bool(
        (h['pct_of_design'] is not None and h['pct_of_design'] < 80) or
        (h['max_cap_pct'] is not None and h['max_cap_pct'] < 80) or
        (h['condition'] and h['condition'] not in ('Normal', None)))
    return h


def suggest_verdict(win, charges, darkwakes, fullwakes, awake_secs, settings, health, tax):
    dur_h = win['hours'] if isinstance(win.get('hours'), float) else \
        (win['end']-win['start']).total_seconds()/3600.0
    dw = len(darkwakes)
    per_hr = dw/dur_h if dur_h else 0
    drain = (charges[0]-charges[-1]) if len(charges) >= 2 else None
    pph = (drain/dur_h) if (drain is not None and dur_h) else None
    bad_settings = [s['key'] for s in settings if s.get('promotes')]
    top = tax.most_common(1)[0] if tax else None

    # Thresholds with reasoning. Apple-normal standby is ~1-5% over 8h, i.e.
    # <=~0.6%/hr, and a clean night is single-digit DarkWakes. The wake *count*
    # and the drain *magnitude* are separate signals and can diverge: an
    # Apple-silicon DarkWake is cheap, so a loop can fire hundreds of times yet
    # move the battery only modestly. We report both honestly instead of
    # crying red whenever the count is high.
    excessive_wakes = dw >= 40 or per_hr >= 8
    high_drain = pph is not None and pph > 1.5
    moderate_drain = pph is not None and pph > 0.6
    culprit = top[0] if top else 'an unknown driver'

    if health.get('degraded') and high_drain and not excessive_wakes:
        cat, color = 'd', 'amber'
        head = "Battery degradation is amplifying an otherwise-normal standby load."
    elif excessive_wakes:
        cat = 'b+c' if bad_settings else 'b'
        head = (f"Excessive wake activity: {dw} DarkWakes (~{per_hr:.0f}/hr) overnight, "
                f"dominated by {culprit}.")
        if bad_settings:
            head += f" Armed by settings: {', '.join(bad_settings)}."
        if high_drain:
            color = 'red'
            head += f" This drove real drain (~{pph:.1f}%/hr)."
        else:
            # loud anomaly, but the magnitude this night was not alarming — say so
            color = 'amber'
            awpct = 100*awake_secs/(dur_h*3600) if dur_h else 0
            mag = f"~{pph:.1f}%/hr" if pph is not None else "the observed drain"
            head += (f" The machine was awake {awpct:.0f}% of the night, "
                     f"but {mag} is within Apple's normal range — the anomaly is the wake "
                     f"count, not this night's magnitude.")
    elif bad_settings and moderate_drain:
        cat, color = 'c', 'amber'
        head = (f"Settings are promoting overnight drain ({', '.join(bad_settings)}); "
                f"wake count itself is not extreme.")
    else:
        cat, color = 'a', 'green'
        head = "Normal standby behaviour — nothing to fix."
    return {'category': cat, 'color': color, 'headline': head,
            'darkwakes': dw, 'per_hr': round(per_hr, 1),
            'pct_per_hr': round(pph, 2) if pph is not None else None,
            'bad_settings': bad_settings,
            'top_reason': top[0] if top else None,
            'top_reason_count': top[1] if top else None,
            'battery_degraded': health.get('degraded')}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workdir', default='/tmp/battery-drain')
    ap.add_argument('--start', default=None)
    ap.add_argument('--end', default=None)
    ap.add_argument('--out', default=None)
    a = ap.parse_args()
    s = datetime.strptime(a.start, '%Y-%m-%d %H:%M:%S') if a.start else None
    e = datetime.strptime(a.end, '%Y-%m-%d %H:%M:%S') if a.end else None
    data = analyze(a.workdir, s, e)
    out = a.out or os.path.join(a.workdir, 'analysis.json')
    json.dump(data, open(out, 'w'), indent=1)
    w = data['window']; b = data['battery']; wk = data['wakes']; v = data['verdict']
    print(f"Window: {w['start']} -> {w['end']} ({w['hours']}h) "
          f"[{'AMBIGUOUS' if w['ambiguous'] else 'clear'}, {w['source']}]")
    if w['ambiguous']:
        print("  Candidate windows (confirm with user):")
        for c in w['candidates']:
            print(f"    {c['start']} -> {c['end']} ({c['hours']}h)")
    print(f"Battery: {b['charge_start']}% -> {b['charge_end']}%  "
          f"(delta {b['delta_pp']}pp, {b['pct_per_hr']}%/hr, ~{b['mah_drained']}mAh)")
    print(f"Wakes: {wk['darkwake_count']} DarkWake + {wk['user_wake_count']} user wake, "
          f"{wk['per_hour']}/hr, awake {wk['awake_min']}min ({wk['awake_pct']}%)")
    print(f"Verdict ({v['category']}/{v['color']}): {v['headline']}")
    print(f"Wrote {out}")


if __name__ == '__main__':
    main()
