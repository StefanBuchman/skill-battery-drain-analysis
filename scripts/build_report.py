#!/usr/bin/env python3
"""
Render analysis.json (from analyze.py) into a single self-contained HTML report,
styled as a dark/light analytics dashboard with a sleep-stage "staircase" view.

Zero external dependencies: all CSS/JS/icons inline, chart on <canvas> with
vanilla JS, day/night toggle (persisted in localStorage), renders fully offline.

Usage: build_report.py [--in analysis.json] [--out ~/Desktop/battery-drain-report.html]
"""
import json, argparse, os, html
from datetime import datetime


def esc(s):
    return html.escape(str(s), quote=True)


# --- tiny inline icon set (stroke-based, currentColor) ------------------------
ICON = {
    'pulse':  '<path d="M2 12h4l2.5-7 5 14 2.5-7H22"/>',
    'grid':   '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    'chart':  '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
    'file':   '<path d="M6 2h8l4 4v16H6z"/><path d="M14 2v4h4"/>',
    'gear':   '<circle cx="12" cy="12" r="3.2"/><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>',
    'sun':    '<circle cx="12" cy="12" r="4.2"/><path d="M12 1.5v3M12 19.5v3M1.5 12h3M19.5 12h3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>',
    'moon':   '<path d="M20 14.5A8 8 0 019.5 4 8.2 8.2 0 1020 14.5z"/>',
    'laptop': '<rect x="4" y="5" width="16" height="11" rx="1.5"/><path d="M2 20h20"/>',
    'export': '<path d="M12 15V3M8 7l4-4 4 4"/><path d="M4 15v4a2 2 0 002 2h12a2 2 0 002-2v-4"/>',
    'trend-down': '<path d="M3 7l6 6 4-4 8 8"/><path d="M21 15v3h-3"/>',
    'droplet': '<path d="M12 2.5s6 6.7 6 11a6 6 0 11-12 0c0-4.3 6-11 6-11z"/>',
    'wifi':   '<path d="M2 8.5a15 15 0 0120 0M5 12a10 10 0 0114 0M8.5 15.5a5 5 0 017 0"/><circle cx="12" cy="19" r="1"/>',
    'clock':  '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>',
    'shield': '<path d="M12 2l8 3v6c0 5-3.4 8.5-8 11-4.6-2.5-8-6-8-11V5z"/>',
    'bolt':   '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
    'bulb':   '<path d="M9 18h6M10 22h4M12 2a7 7 0 00-4 12.7c.6.5 1 1.3 1 2.1V18h6v-1.2c0-.8.4-1.6 1-2.1A7 7 0 0012 2z"/>',
    'warn':   '<path d="M12 3l10 17H2z"/><path d="M12 10v5M12 18h.01"/>',
    'check':  '<path d="M20 6L9 17l-5-5"/>',
    'stairs': '<path d="M3 20h4v-4h4v-4h4V8h4V4"/>',
    'battery':'<rect x="2" y="7" width="18" height="10" rx="2"/><path d="M22 10v4"/>',
}


def icon(name, cls='', size=18, sw=1.7):
    return (f'<svg class="{cls}" viewBox="0 0 24 24" width="{size}" height="{size}" '
            f'fill="none" stroke="currentColor" stroke-width="{sw}" '
            f'stroke-linecap="round" stroke-linejoin="round">{ICON[name]}</svg>')


# --- section builders ---------------------------------------------------------
def build(d):
    w, b, wk, v = d['window'], d['battery'], d['wakes'], d['verdict']
    h, sc = d['health'], d['staircase']
    start = datetime.fromisoformat(w['start'])
    end = datetime.fromisoformat(w['end'])
    date_lbl = datetime.fromisoformat(d['generated']).strftime('%b %-d, %Y at %-I:%M %p')
    win_lbl = (f"{start.strftime('%b %-d, %Y %-I:%M %p')} &rarr; "
               f"{end.strftime('%-I:%M %p')} "
               f"({int(w['hours'])}h {int(round((w['hours']-int(w['hours']))*60))}m)")

    sev = {'red': ('HIGH IMPACT', 'red'), 'amber': ('MEDIUM IMPACT', 'amber'),
           'green': ('HEALTHY', 'green')}[v['color']]

    # root-cause chips
    chips = "".join(f'<span class="chip">{esc(s["key"])} <b>{esc(s["value"])}</b></span>'
                    for s in d['settings'] if s['promotes'])
    if not chips:
        chips = '<span class="chip muted">no drain-promoting settings</span>'
    banner_note = ("The battery is in excellent condition "
                   f"({h['max_cap_pct']}% max capacity). Drain is driven by "
                   "wake activity, not battery health." if not h.get('degraded')
                   else "Battery capacity is reduced — degradation is a contributing factor.")

    # KPI cards
    def kpi(ic, accent, val, unit, lab, sub):
        u = f'<span class="u">{unit}</span>' if unit else ''
        return (f'<div class="kpi"><div class="kpi-ic {accent}">{icon(ic, size=17)}</div>'
                f'<div class="kpi-v">{val}{u}</div>'
                f'<div class="kpi-l">{lab}</div><div class="kpi-s">{sub}</div></div>')
    kpis = "".join([
        kpi('trend-down', 'purple',
            f'&minus;{b["delta_pp"]}' if b['delta_pp'] is not None else 'n/a', 'pp',
            'Battery delta', f'{b["charge_start"]}% &rarr; {b["charge_end"]}%'),
        kpi('droplet', 'blue', b['pct_per_hr'] if b['pct_per_hr'] is not None else 'n/a',
            '%/hr', 'Drain rate', f'over {w["hours"]} h'),
        kpi('wifi', 'orange', f'{wk["darkwake_count"]:,}', '',
            'DarkWakes', f'+{wk["user_wake_count"]} user wake'),
        kpi('clock', 'cyan', wk['awake_min'], 'min', 'Total awake time',
            f'{wk["awake_pct"]}% of window'),
        kpi('shield', 'green', f'{h["max_cap_pct"]}%' if h['max_cap_pct'] else 'n/a', '',
            'Battery health', f'{h["cycles"]} cycles'),
        kpi('bolt', 'yellow', f'~{b["mah_drained"]}' if b['mah_drained'] else 'n/a', 'mAh',
            'Energy drained', f'~{b["avg_ma"]} mA avg' if b['avg_ma'] else 'this window'),
    ])

    # insights column
    avg_iv = round((end-start).total_seconds()/max(1, wk['darkwake_count']))
    key_insight = (f"A persistent {v.get('top_reason','Wi-Fi keepalive')} loop dark-woke the "
                   f"Mac about every {avg_iv}s, so it never stayed asleep long enough to reach "
                   f"the low-power hibernate step (longest unbroken sleep: "
                   f"{sc['longest_sleep_min']:.0f} min).")
    anomaly = (f"Wake count is elevated: {wk['darkwake_count']:,} DarkWakes. A cleanly sleeping "
               f"Mac shows well under 100 overnight, and reaches deep hibernate — this one did not.")
    # recommendations (short)
    recs = [f"Disable {s['key']} on battery" for s in d['settings'] if s['promotes']]
    if v['category'].startswith('b'):
        recs.append("Investigate the chatty Wi-Fi peer / router")
    recs.append("Re-run after one clean night to confirm")
    recs = recs[:4]
    rec_html = "".join(f'<li>{icon("check", "ok", 14)}<span>{esc(r)}</span></li>' for r in recs)

    conf = ('High' if (not w['ambiguous'] and b['on_ac_fraction'] < 0.2)
            else 'Medium' if not w['ambiguous'] else 'Low')
    conf_fill = {'High': 8, 'Medium': 5, 'Low': 3}[conf]
    conf_segs = "".join(f'<i class="{"on" if k < conf_fill else ""}"></i>' for k in range(8))

    # sleep staircase steps
    steps = ""
    for st in sc['stages']:
        state = ('current' if st.get('current') else 'reached' if st['reached'] else 'missed')
        badge = ('<span class="st-badge cur">stuck here</span>' if st.get('current') and not sc['reached_deep_sleep']
                 else '<span class="st-badge ok">reached</span>' if st['reached']
                 else '<span class="st-badge miss">never reached</span>')
        steps += (f'<div class="step {state}" style="margin-left:{st["level"]*44}px">'
                  f'<div class="step-hd"><span class="step-name">{esc(st["name"])}</span>'
                  f'<span class="step-sub">{esc(st["sub"])}</span>{badge}</div>'
                  f'<div class="step-detail">{esc(st["detail"])}</div></div>')
    stair_stats = "".join(
        f'<div class="ss-stat"><div class="ss-v">{val}</div><div class="ss-l">{lab}</div></div>'
        for val, lab in [
            (f'{sc["longest_sleep_min"]:.0f} min', 'Longest unbroken sleep'),
            (f'{sc["median_gap_s"]}s', 'Median gap between wakes'),
            (f'{sc["hibernate_in_window"]}', 'Hibernate descents (window)'),
            (sc['deepest_reached'], 'Deepest step reached'),
        ])

    # descent budget bar: longest unbroken sleep vs the threshold to drop into
    # Standby/Hibernate
    de = sc['descent']
    reached = de['reached']
    fillcls = 'ok' if reached else 'short'
    approx_mark = '&asymp;' if de['approx'] else ''
    ticks = "".join(
        f'<i class="dtick" style="left:{min(100.0, 100.0*iv/de["threshold_min"]):.1f}%"></i>'
        for iv in sc.get('top_intervals_min', [])[1:] if iv > 0)
    if reached:
        cap = ("The longest unbroken sleep reached the descent threshold, so the Mac was able "
               "to drop into deep sleep.")
    else:
        cap = (f"Fell about {de['shortfall_min']} min short. macOS only descends after "
               f"<i>continuous</i> sleep, and wakes reset this clock — here about every "
               f"{avg_iv}s — so no single stretch came close to the threshold.")
    cap += f" Threshold source: {esc(de['threshold_source'])}."
    descent_html = f'''
      <div class="descent">
        <div class="descent-hd">
          <span class="descent-t">Descent budget <span class="mut">&mdash; unbroken sleep needed to reach Standby / Hibernate</span></span>
          <span class="descent-num {fillcls}">{de['longest_min']:.0f} min <span class="mut">/ {approx_mark}{de['threshold_min']} min</span></span>
        </div>
        <div class="descent-track">
          <div class="descent-fill {fillcls}" style="width:{max(1.2, de['budget_pct'])}%"></div>
          {ticks}
          <div class="descent-flag"><span></span><label>descent point</label></div>
        </div>
        <p class="descent-cap">{cap}</p>
      </div>'''

    # taxonomy / requesters / settings / health tables
    tot = sum(t['count'] for t in d['taxonomy']) or 1
    tax_rows = "".join(
        f"<tr><td>{esc(t['reason'])}</td><td class='num'>{t['count']:,}</td>"
        f"<td class='num'>{100*t['count']/tot:.1f}%</td><td class='mut'>{esc(t['explanation'])}</td></tr>"
        for t in d['taxonomy'])
    req_rows = "".join(
        f"<tr><td><code>{esc(r['process'])}</code></td><td><code>{esc(r['request'])}</code></td>"
        f"<td class='num'>{r['count']:,}</td><td class='mut'>{esc(r['info'])}</td></tr>"
        for r in d['requesters']) or "<tr><td colspan=4 class='mut'>none in window</td></tr>"
    def set_row(s):
        tag = ("<span class='pill bad'>promotes wake</span>" if s['promotes']
               else "<span class='pill ok'>fine</span>")
        cmd = (f"<code>{esc(s['cmd'])}</code>" if s['cmd'].startswith('sudo')
               else f"<span class='mut'>{esc(s['cmd'])}</span>")
        return (f"<tr><td><code>{esc(s['key'])}</code></td><td class='num'>{esc(s['value'])}</td>"
                f"<td>{tag}</td><td>{cmd}</td><td class='mut'>{esc(s['note'])}</td></tr>")
    set_rows = "".join(set_row(s) for s in d['settings']) or \
        "<tr><td colspan=5 class='mut'>settings unavailable</td></tr>"
    hstats = "".join(
        f"<div class='hstat'><div class='v'>{val}</div><div class='l'>{lab}</div></div>"
        for val, lab in [
            (esc(h['condition'] or 'n/a'), 'Condition'),
            (h['cycles'] if h['cycles'] is not None else 'n/a', 'Cycle count'),
            (f"{h['max_cap_pct']}%" if h['max_cap_pct'] else 'n/a', 'Max capacity'),
            (f"{h['raw_max_mah']}/{h['design_mah']}" if h.get('raw_max_mah') and h.get('design_mah') else 'n/a', 'Full / design mAh'),
            (f"{h['pct_of_design']}%" if h.get('pct_of_design') else 'n/a', 'Capacity vs design'),
        ])
    degr = ("Degradation IS a factor — see recommendations." if h.get('degraded')
            else "Healthy cell — the percentage drop is real energy, not a worn-gauge artefact. "
                 "Degradation is ruled out.")

    amb = ""
    if w.get('ambiguous'):
        cand = "".join(f"<li>{esc(c['start'])} &rarr; {esc(c['end'])} ({c['hours']}h)</li>"
                       for c in w.get('candidates', []))
        amb = (f"<div class='warnbar'>{icon('warn', size=15)} <div><b>Window was ambiguous</b> — "
               f"multiple long sleeps found; using the longest. Others:<ul>{cand}</ul></div></div>")

    deep_note = v.get('deep_sleep_note', '')
    deep_note_html = f'<p class="deepnote">{icon("stairs", size=15)} {esc(deep_note)}</p>' if deep_note else ''

    chart_json = json.dumps({'dur': (end-start).total_seconds(), 'bins': d['bins'],
                             'bin_s': d['bin_s'], 'charge': d['charge_transitions'],
                             'startMs': [start.year, start.month-1, start.day,
                                         start.hour, start.minute, start.second]})

    return (
        HEAD + '<style>' + CSS + '</style>\n'
        + f'''<div class="app" data-verdict="{v['color']}">
  <aside class="rail">
    <div class="logo">{icon('pulse', size=20, sw=2)}</div>
    <nav>
      <a class="nav on" href="#top" title="Overview">{icon('grid')}</a>
      <a class="nav" href="#timeline" title="Timeline">{icon('chart')}</a>
      <a class="nav" href="#staircase" title="Sleep staircase">{icon('stairs')}</a>
      <a class="nav" href="#detail" title="Detail">{icon('file')}</a>
    </nav>
    <div class="rail-b">
      <button id="theme" class="nav tgl" title="Toggle day / night">{icon('moon','di')}{icon('sun','li')}</button>
      <div class="avatar" title="This Mac">{icon('laptop', size=16)}</div>
    </div>
  </aside>

  <main class="main" id="top">
    <header class="head">
      <div>
        <h1>Overnight Battery Drain Report</h1>
        <p class="sub">MacBook (Apple silicon) &middot; Retrospective <code>pmset</code> log analysis</p>
        <p class="sub2">Generated {date_lbl} &middot; Analysis window: <b>{win_lbl}</b>
          <span class="tagmini">{esc(w['source'])}-detected</span></p>
      </div>
      <button class="export" onclick="window.print()">{icon('export', size=15)} Export Report</button>
    </header>
    {amb}

    <section class="verdict {sev[1]}">
      <div class="v-ic">{icon('pulse', size=30, sw=2.2)}<span class="v-glow"></span></div>
      <div class="v-body">
        <div class="v-tags"><span class="v-tag">VERDICT</span><span class="v-sev">{sev[0]}</span></div>
        <div class="v-head">{esc(v['headline'].split('.')[0])}.</div>
        <div class="v-txt">{esc('.'.join(v['headline'].split('.')[1:]).strip())}</div>
      </div>
      <div class="v-side">
        <p>{banner_note}</p>
        <div class="v-root">Root cause</div>
        <div class="chips">{chips}</div>
      </div>
    </section>

    <section class="strip">{kpis}</section>

    <section class="grid2">
      <div class="card chartcard" id="timeline">
        <div class="card-hd">
          <div><h2>Overnight Timeline</h2>
            <p class="mut">Battery level, DarkWake density, and sleep state across the window.</p></div>
          <div class="legend">
            <span><i class="sw blue"></i>Battery %</span>
            <span><i class="sw orange"></i>DarkWake density</span>
            <span><i class="sw green"></i>Asleep</span>
          </div>
        </div>
        <canvas id="tl" width="1720" height="470"></canvas>
        <div class="band-wrap"><canvas id="band" width="1720" height="46"></canvas></div>
        <p class="cap">{icon('bolt', size=13)} Bar height = share of each 10-minute block the system spent awake. Green strip = asleep, orange ticks = wakes.</p>
      </div>

      <div class="insights">
        <div class="card ins"><div class="ins-h">{icon('bulb','ic-blue',16)} Key Insight</div>
          <p>{esc(key_insight)}</p></div>
        <div class="card ins"><div class="ins-h">{icon('warn','ic-orange',16)} Anomaly Detected</div>
          <p>{esc(anomaly)}</p></div>
        <div class="card ins"><div class="ins-h">{icon('check','ic-green',16)} Recommendations</div>
          <ul class="reclist">{rec_html}</ul></div>
        <div class="card ins conf"><div class="conf-row"><span>Analysis confidence</span><b>{conf}</b></div>
          <div class="conf-bar">{conf_segs}</div></div>
      </div>
    </section>

    <section class="card stair" id="staircase">
      <div class="card-hd">
        <div><h2>{icon('stairs', size=17)} Sleep-stage descent</h2>
          <p class="mut">Apple silicon steps down through progressively deeper sleep. Reaching the
          bottom (hibernate) is where the big power savings are.</p></div>
      </div>
      <div class="stair-grid">
        <div class="steps">{steps}</div>
        <div class="ss-stats">{stair_stats}</div>
      </div>
      {descent_html}
      {deep_note_html}
    </section>

    <section id="detail">
      <h2 class="sec">Wake-reason taxonomy</h2>
      <div class="tbl"><table><thead><tr><th>Reason / driver string</th><th class="num">Count</th><th class="num">Share</th><th>What it means</th></tr></thead><tbody>{tax_rows}</tbody></table></div>

      <h2 class="sec">Wake requesters <span class="mut" style="font-weight:400">— usually symptoms, re-armed each cycle</span></h2>
      <div class="tbl"><table><thead><tr><th>Process</th><th>Request</th><th class="num">Times armed</th><th>Role</th></tr></thead><tbody>{req_rows}</tbody></table></div>

      <h2 class="sec">Settings audit <span class="mut" style="font-weight:400">— recommendations only, nothing was changed</span></h2>
      <div class="tbl"><table><thead><tr><th>Setting</th><th class="num">Value</th><th>Assessment</th><th>Change command</th><th>Notes</th></tr></thead><tbody>{set_rows}</tbody></table></div>

      <h2 class="sec">Battery health</h2>
      <div class="hcard">{hstats}</div>
      <p class="mut" style="margin-top:10px">{degr}</p>

      <details><summary>How to read this report</summary>
<pre>Sleep     - entered a sleep state          DarkWake  - low-power wake, screen OFF
Wake      - full wake, screen ON (you)      E_TKO_*   - Wi-Fi TCP KeepAlive Offload errors
Deep Idle - Apple-silicon base sleep        Hibernate - RAM written to sleepimage, lowest power
Read-only analysis of filtered `pmset -g log` + system_profiler + ioreg.
No live samplers were run and no power settings were changed.</pre></details>
    </section>

    <footer class="foot">{icon('battery', size=14)} Read-only forensic analysis &middot; timestamps in local time &middot;
      data source: <code>pmset</code> system logs &middot; all <code>sudo pmset</code> commands are recommendations to run manually.</footer>
  </main>
</div>
<script>
const D = {chart_json};
''' + JS + '\n</script>\n')


HEAD = ('<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<title>Overnight Battery Drain Report</title>\n')

CSS = r"""
:root{
 --bg:#080b11; --bg-glow1:#12213f; --bg-glow2:#1a1024;
 --panel:rgba(255,255,255,.026); --panel2:#111620; --hair:rgba(255,255,255,.075);
 --hair2:rgba(255,255,255,.05); --ink:#e9edf4; --mut:#8892a3; --faint:#5c6675;
 --rail:#0b0f16;
 --blue:#4c8dff; --cyan:#33c9d6; --orange:#f5893b; --amber:#f0b24a;
 --green:#43c98a; --purple:#9b8cff; --red:#ff5d5d; --yellow:#f5c542;
 --shadow:0 1px 0 rgba(255,255,255,.04) inset, 0 8px 24px rgba(0,0,0,.35);
 --font:-apple-system,"SF Pro Text","SF Pro Display",system-ui,"Segoe UI",Roboto,sans-serif;
 --mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace;
}
[data-theme="light"]{
 --bg:#eef1f6; --bg-glow1:#dbe6ff; --bg-glow2:#f0e6f7;
 --panel:#ffffff; --panel2:#ffffff; --hair:rgba(12,22,44,.10); --hair2:rgba(12,22,44,.07);
 --ink:#141a24; --mut:#5a6675; --faint:#8a94a4; --rail:#ffffff;
 --blue:#2f6fe0; --cyan:#1799a8; --orange:#dd6f22; --amber:#c98a1a;
 --green:#1f9e63; --purple:#6d5ce0; --red:#d8443c; --yellow:#b98a10;
 --shadow:0 1px 2px rgba(20,30,50,.05), 0 8px 22px rgba(30,45,80,.07);
}
*{box-sizing:border-box}
html,body{margin:0}
body{background:var(--bg);color:var(--ink);font-family:var(--font);
 font-size:14.5px;line-height:1.5;-webkit-font-smoothing:antialiased;
 background-image:radial-gradient(1100px 620px at 78% -8%,var(--bg-glow1),transparent 60%),
   radial-gradient(900px 560px at -6% 8%,var(--bg-glow2),transparent 55%);
 background-attachment:fixed;}
code{font-family:var(--mono);font-size:.86em;background:rgba(127,127,127,.14);padding:1px 5px;border-radius:5px}
.mut{color:var(--mut)}
h1{font-size:26px;font-weight:700;letter-spacing:-.02em;margin:0 0 4px}
h2{font-size:16px;font-weight:650;letter-spacing:-.01em;margin:0;display:flex;align-items:center;gap:7px}
.app{display:flex;min-height:100vh}

/* rail */
.rail{width:66px;flex:0 0 66px;background:var(--rail);border-right:1px solid var(--hair);
 display:flex;flex-direction:column;align-items:center;padding:16px 0;gap:8px;position:sticky;top:0;height:100vh}
.logo{width:40px;height:40px;border-radius:12px;display:grid;place-items:center;color:#fff;margin-bottom:10px;
 background:linear-gradient(135deg,var(--blue),var(--purple));box-shadow:0 6px 18px rgba(76,141,255,.4)}
.rail nav{display:flex;flex-direction:column;gap:6px;flex:1}
.nav{width:40px;height:40px;border-radius:11px;display:grid;place-items:center;color:var(--faint);
 border:1px solid transparent;background:none;cursor:pointer;text-decoration:none;transition:.15s}
.nav:hover{color:var(--ink);background:var(--panel);border-color:var(--hair2)}
.nav.on{color:var(--blue);background:color-mix(in srgb,var(--blue) 14%,transparent);border-color:color-mix(in srgb,var(--blue) 30%,transparent)}
.rail-b{display:flex;flex-direction:column;align-items:center;gap:10px}
.avatar{width:34px;height:34px;border-radius:50%;display:grid;place-items:center;color:var(--mut);
 background:var(--panel);border:1px solid var(--hair)}
.tgl .li{display:none}
[data-theme="light"] .tgl .di{display:none}
[data-theme="light"] .tgl .li{display:block}

/* main */
.main{flex:1;min-width:0;padding:26px 30px 60px;max-width:1420px}
.head{display:flex;justify-content:space-between;align-items:flex-start;gap:20px;margin-bottom:20px}
.sub{color:var(--mut);margin:0;font-size:13px}
.sub2{color:var(--faint);margin:5px 0 0;font-size:12.5px}
.sub2 b{color:var(--mut);font-weight:600}
.tagmini{font-size:10.5px;color:var(--mut);border:1px solid var(--hair);border-radius:20px;padding:1px 7px;margin-left:5px}
.export{display:inline-flex;align-items:center;gap:7px;background:var(--panel);color:var(--ink);
 border:1px solid var(--hair);border-radius:10px;padding:9px 14px;font-size:13px;font-family:inherit;
 cursor:pointer;box-shadow:var(--shadow);white-space:nowrap}
.export:hover{border-color:color-mix(in srgb,var(--blue) 40%,var(--hair))}

/* verdict */
.verdict{position:relative;display:grid;grid-template-columns:auto 1fr minmax(230px,290px);gap:22px;
 align-items:center;border-radius:18px;padding:22px 24px;margin-bottom:22px;overflow:hidden;
 border:1px solid var(--hair);background:var(--panel);box-shadow:var(--shadow)}
.verdict.red{border-color:color-mix(in srgb,var(--red) 45%,var(--hair));
 background:linear-gradient(100deg,color-mix(in srgb,var(--red) 12%,transparent),transparent 55%),var(--panel)}
.verdict.amber{border-color:color-mix(in srgb,var(--amber) 42%,var(--hair));
 background:linear-gradient(100deg,color-mix(in srgb,var(--amber) 11%,transparent),transparent 55%),var(--panel)}
.verdict.green{border-color:color-mix(in srgb,var(--green) 40%,var(--hair));
 background:linear-gradient(100deg,color-mix(in srgb,var(--green) 10%,transparent),transparent 55%),var(--panel)}
.v-ic{position:relative;width:96px;height:96px;border-radius:50%;display:grid;place-items:center;color:var(--red)}
.verdict.amber .v-ic{color:var(--amber)} .verdict.green .v-ic{color:var(--green)}
.v-ic{background:radial-gradient(circle at 50% 50%,color-mix(in srgb,currentColor 26%,transparent),transparent 68%);
 border:1px solid color-mix(in srgb,currentColor 35%,transparent)}
.v-glow{position:absolute;inset:-6px;border-radius:50%;border:1px solid color-mix(in srgb,currentColor 30%,transparent);
 animation:pulse 2.6s ease-out infinite}
@keyframes pulse{0%{transform:scale(.9);opacity:.7}70%{transform:scale(1.5);opacity:0}100%{opacity:0}}
.v-tags{display:flex;gap:8px;align-items:center;margin-bottom:7px}
.v-tag{font-size:11px;font-weight:700;letter-spacing:.05em;color:var(--ink);border:1px solid var(--hair);padding:2px 9px;border-radius:6px}
.v-sev{font-size:11px;font-weight:700;letter-spacing:.05em;color:var(--red)}
.verdict.amber .v-sev{color:var(--amber)} .verdict.green .v-sev{color:var(--green)}
.v-head{font-size:18px;font-weight:650;letter-spacing:-.01em;line-height:1.3}
.v-txt{color:var(--mut);font-size:13.5px;margin-top:5px}
.v-side{border-left:1px solid var(--hair);padding-left:20px;align-self:stretch;display:flex;flex-direction:column;justify-content:center}
.v-side p{margin:0 0 12px;font-size:12.5px;color:var(--mut)}
.v-root{font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--faint);margin-bottom:7px}
.chips{display:flex;flex-wrap:wrap;gap:7px}
.chip{font-family:var(--mono);font-size:11.5px;color:var(--ink);background:color-mix(in srgb,var(--red) 12%,transparent);
 border:1px solid color-mix(in srgb,var(--red) 30%,transparent);border-radius:7px;padding:3px 8px}
.verdict.amber .chip{background:color-mix(in srgb,var(--amber) 12%,transparent);border-color:color-mix(in srgb,var(--amber) 30%,transparent)}
.chip.muted{background:var(--panel);border-color:var(--hair);color:var(--mut)}
.chip b{color:var(--amber)} .verdict.red .chip b{color:var(--red)}

/* kpi strip */
.strip{display:grid;grid-template-columns:repeat(6,1fr);gap:13px;margin-bottom:22px}
.kpi{background:var(--panel);border:1px solid var(--hair);border-radius:15px;padding:15px 15px 14px;box-shadow:var(--shadow)}
.kpi-ic{width:34px;height:34px;border-radius:10px;display:grid;place-items:center;margin-bottom:12px}
.kpi-ic.purple{color:var(--purple);background:color-mix(in srgb,var(--purple) 15%,transparent)}
.kpi-ic.blue{color:var(--blue);background:color-mix(in srgb,var(--blue) 15%,transparent)}
.kpi-ic.orange{color:var(--orange);background:color-mix(in srgb,var(--orange) 15%,transparent)}
.kpi-ic.cyan{color:var(--cyan);background:color-mix(in srgb,var(--cyan) 15%,transparent)}
.kpi-ic.green{color:var(--green);background:color-mix(in srgb,var(--green) 15%,transparent)}
.kpi-ic.yellow{color:var(--yellow);background:color-mix(in srgb,var(--yellow) 16%,transparent)}
.kpi-v{font-size:25px;font-weight:680;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.kpi-v .u{font-size:13px;font-weight:500;color:var(--mut);margin-left:3px}
.kpi-l{font-size:12.5px;margin-top:3px}
.kpi-s{font-size:11.5px;color:var(--faint);margin-top:2px}

/* grid2 */
.grid2{display:grid;grid-template-columns:1fr minmax(290px,330px);gap:16px;margin-bottom:16px}
.card{background:var(--panel);border:1px solid var(--hair);border-radius:16px;box-shadow:var(--shadow)}
.chartcard{padding:18px 20px 14px}
.card-hd{display:flex;justify-content:space-between;align-items:flex-start;gap:14px;margin-bottom:6px}
.card-hd .mut{font-size:12px;margin:3px 0 0}
.legend{display:flex;gap:14px;font-size:11.5px;color:var(--mut);flex-wrap:wrap;padding-top:3px}
.sw{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:-1px}
.sw.blue{background:var(--blue)}.sw.orange{background:var(--orange)}.sw.green{background:var(--green)}
canvas{width:100%;height:auto;display:block}
.band-wrap{margin-top:6px}
.cap{display:flex;align-items:center;gap:6px;font-size:11.5px;color:var(--faint);margin:10px 0 2px}

/* insights */
.insights{display:flex;flex-direction:column;gap:13px}
.ins{padding:15px 16px}
.ins-h{display:flex;align-items:center;gap:8px;font-weight:620;font-size:13.5px;margin-bottom:8px}
.ins p{margin:0;font-size:12.7px;color:var(--mut)}
.ic-blue{color:var(--blue)}.ic-orange{color:var(--orange)}.ic-green{color:var(--green)}
.reclist{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:8px}
.reclist li{display:flex;gap:9px;align-items:flex-start;font-size:12.7px;color:var(--ink)}
.reclist .ok{color:var(--green);flex:0 0 auto;margin-top:1px}
.conf{padding:14px 16px}
.conf-row{display:flex;justify-content:space-between;font-size:12.5px;color:var(--mut);margin-bottom:9px}
.conf-row b{color:var(--green)}
.conf-bar{display:flex;gap:4px}
.conf-bar i{flex:1;height:6px;border-radius:3px;background:var(--hair)}
.conf-bar i.on{background:linear-gradient(90deg,var(--green),var(--cyan))}

/* staircase */
.stair{padding:20px 22px;margin-bottom:16px}
.stair-grid{display:grid;grid-template-columns:1fr 260px;gap:24px;margin-top:8px}
.steps{position:relative}
.step{position:relative;border:1px solid var(--hair);border-radius:12px;padding:11px 15px;margin-bottom:10px;background:var(--panel2)}
.step.reached{border-color:color-mix(in srgb,var(--green) 30%,var(--hair))}
.step.current{border-color:color-mix(in srgb,var(--orange) 55%,var(--hair));
 background:linear-gradient(100deg,color-mix(in srgb,var(--orange) 9%,transparent),transparent),var(--panel2);
 box-shadow:0 0 0 1px color-mix(in srgb,var(--orange) 22%,transparent)}
.step.missed{border-style:dashed;opacity:.72}
.step-hd{display:flex;align-items:center;gap:10px}
.step-name{font-weight:640;font-size:14px}
.step-sub{font-size:11.5px;color:var(--faint);font-family:var(--mono)}
.step-detail{font-size:12.3px;color:var(--mut);margin-top:4px}
.st-badge{margin-left:auto;font-size:10.5px;font-weight:650;padding:2px 9px;border-radius:20px;letter-spacing:.03em}
.st-badge.ok{color:var(--green);background:color-mix(in srgb,var(--green) 14%,transparent)}
.st-badge.cur{color:var(--orange);background:color-mix(in srgb,var(--orange) 15%,transparent)}
.st-badge.miss{color:var(--faint);background:var(--hair2);border:1px dashed var(--hair)}
.ss-stats{display:flex;flex-direction:column;gap:10px}
.ss-stat{border:1px solid var(--hair);border-radius:12px;padding:11px 14px;background:var(--panel2)}
.ss-v{font-size:19px;font-weight:680;letter-spacing:-.01em}
.ss-l{font-size:11.5px;color:var(--faint);margin-top:1px}
.descent{margin-top:20px;border-top:1px solid var(--hair);padding-top:16px}
.descent-hd{display:flex;justify-content:space-between;align-items:baseline;gap:12px;font-size:13px;margin-bottom:11px;flex-wrap:wrap}
.descent-t{font-weight:620}
.descent-num{font-variant-numeric:tabular-nums;font-weight:670;font-family:var(--mono);font-size:12.5px}
.descent-num.short{color:var(--orange)} .descent-num.ok{color:var(--green)}
.descent-track{position:relative;height:22px;border-radius:7px;background:var(--panel2);border:1px solid var(--hair)}
.descent-fill{position:absolute;left:0;top:0;bottom:0;border-radius:6px 3px 3px 6px;min-width:3px}
.descent-fill.short{background:linear-gradient(90deg,color-mix(in srgb,var(--orange) 55%,transparent),var(--orange))}
.descent-fill.ok{background:linear-gradient(90deg,color-mix(in srgb,var(--green) 55%,transparent),var(--green))}
.dtick{position:absolute;top:3px;bottom:3px;width:2px;border-radius:2px;background:color-mix(in srgb,var(--orange) 45%,transparent)}
.descent-flag{position:absolute;top:-5px;bottom:-5px;right:0;width:0}
.descent-flag span{position:absolute;top:0;bottom:0;right:0;width:2px;background:var(--faint);border-radius:2px}
.descent-flag label{position:absolute;right:0;top:-16px;font-size:10px;color:var(--mut);white-space:nowrap;letter-spacing:.02em}
.descent-cap{font-size:12px;color:var(--mut);margin:14px 0 0}
.deepnote{display:flex;gap:8px;align-items:flex-start;font-size:12.7px;color:var(--mut);
 margin:16px 0 0;padding:12px 14px;border-radius:11px;
 background:color-mix(in srgb,var(--orange) 8%,transparent);border:1px solid color-mix(in srgb,var(--orange) 22%,var(--hair))}
.deepnote svg{color:var(--orange);flex:0 0 auto;margin-top:1px}

/* tables */
.sec{margin:30px 0 12px;font-size:15px;padding-bottom:8px;border-bottom:1px solid var(--hair)}
.tbl{overflow-x:auto;border:1px solid var(--hair);border-radius:14px;background:var(--panel);box-shadow:var(--shadow)}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{text-align:left;padding:10px 14px;border-bottom:1px solid var(--hair2);vertical-align:top}
th{font-size:11px;letter-spacing:.04em;text-transform:uppercase;color:var(--faint);font-weight:600}
tbody tr:last-child td{border-bottom:none}
tbody tr:hover{background:rgba(127,127,127,.045)}
td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.pill{font-size:10.5px;padding:2px 9px;border-radius:20px;white-space:nowrap;font-weight:650}
.pill.bad{background:color-mix(in srgb,var(--amber) 15%,transparent);color:var(--amber)}
.pill.ok{background:color-mix(in srgb,var(--green) 15%,transparent);color:var(--green)}
.hcard{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.hstat{background:var(--panel);border:1px solid var(--hair);border-radius:12px;padding:13px 15px;box-shadow:var(--shadow)}
.hstat .v{font-size:19px;font-weight:670}
.hstat .l{font-size:11.5px;color:var(--faint);margin-top:2px}
details{background:var(--panel);border:1px solid var(--hair);border-radius:12px;padding:2px 16px;margin-top:16px}
summary{cursor:pointer;padding:11px 0;font-weight:600;font-size:13px}
details pre{background:rgba(127,127,127,.08);padding:12px 14px;border-radius:9px;overflow-x:auto;
 font-size:11.5px;line-height:1.55;white-space:pre;margin:2px 0 12px;font-family:var(--mono)}
.warnbar{display:flex;gap:10px;align-items:flex-start;background:color-mix(in srgb,var(--amber) 10%,transparent);
 border:1px solid color-mix(in srgb,var(--amber) 30%,var(--hair));border-radius:12px;padding:12px 15px;margin-bottom:18px;font-size:13px}
.warnbar svg{color:var(--amber);flex:0 0 auto;margin-top:2px}.warnbar ul{margin:5px 0 0 16px}
.foot{margin-top:34px;padding-top:16px;border-top:1px solid var(--hair);font-size:11.5px;color:var(--faint);
 display:flex;align-items:center;gap:7px;flex-wrap:wrap}

@media(max-width:1080px){.strip{grid-template-columns:repeat(3,1fr)}.grid2{grid-template-columns:1fr}
 .stair-grid{grid-template-columns:1fr}.verdict{grid-template-columns:auto 1fr}.v-side{grid-column:1/-1;border-left:none;border-top:1px solid var(--hair);padding:14px 0 0}}
@media(max-width:680px){.strip{grid-template-columns:repeat(2,1fr)}.rail{display:none}.main{padding:20px}}
@media print{.rail,.export{display:none}.app{display:block}.main{max-width:none;padding:0}
 body{background:#fff}.card,.kpi,.verdict,.tbl{break-inside:avoid}}
"""

JS = r"""
const root=document.documentElement;
function apply(t){root.setAttribute('data-theme',t);try{localStorage.setItem('bdr-theme',t)}catch(e){};requestAnimationFrame(draw);}
let saved=null;try{saved=localStorage.getItem('bdr-theme')}catch(e){}
apply(saved||'dark');  // default to night mode (matches the report's design language); toggle persists
const tb=document.getElementById('theme');
if(tb)tb.onclick=()=>apply(root.getAttribute('data-theme')==='dark'?'light':'dark');

function draw(){
  const g=n=>getComputedStyle(root).getPropertyValue(n).trim();
  const cBlue=g('--blue'),cOr=g('--orange'),cGrn=g('--green'),cLine=g('--hair'),cMut=g('--faint');
  const cv=document.getElementById('tl');if(!cv)return;const x=cv.getContext('2d');
  const W=cv.width,H=cv.height,L=52,R=54,T=20,B=42,pw=W-L-R,ph=H-T-B;
  x.clearRect(0,0,W,H);
  const dur=D.dur,binS=D.bin_s,bins=D.bins;
  const maxbin=Math.max(1,...bins.map(b=>b.awake_s));
  let ceil=60;while(ceil<maxbin)ceil+=60;
  // right grid + bars
  x.font='11px '+g('--font')||'11px sans-serif';x.textBaseline='middle';
  const cs=D.charge.map(p=>p.pct),pMin=Math.min(100,...cs)-1,pMax=Math.max(0,...cs)+1,span=Math.max(1,pMax-pMin);
  for(let k=0;k<=4;k++){const y=T+ph-ph*k/4;
    x.strokeStyle=cLine;x.globalAlpha=.8;x.beginPath();x.moveTo(L,y);x.lineTo(L+pw,y);x.stroke();x.globalAlpha=1;
    x.fillStyle=cMut;x.textAlign='right';x.fillText(Math.round(pMin+span*k/4)+'%',L-9,y);
    x.textAlign='left';x.fillText(Math.round(ceil*k/4),L+pw+9,y);}
  const bw=pw/bins.length;
  for(const b of bins){const bh=(b.awake_s/ceil)*ph;
    const grd=x.createLinearGradient(0,T+ph-bh,0,T+ph);grd.addColorStop(0,cOr);grd.addColorStop(1,cOr+'55');
    x.fillStyle=grd;x.fillRect(L+b.i*bw+bw*0.16,T+ph-bh,Math.max(1.2,bw*0.68),bh);}
  // battery area + line
  const px=t=>L+(t/dur)*pw, py=p=>T+ph-((p-pMin)/span)*ph;
  if(D.charge.length){
    x.beginPath();D.charge.forEach((p,i)=>{const X=px(p.t),Y=py(p.pct);i?x.lineTo(X,Y):x.moveTo(X,Y);});
    const last=D.charge[D.charge.length-1];x.lineTo(px(last.t),T+ph);x.lineTo(px(D.charge[0].t),T+ph);x.closePath();
    const ag=x.createLinearGradient(0,T,0,T+ph);ag.addColorStop(0,cBlue+'44');ag.addColorStop(1,cBlue+'00');
    x.fillStyle=ag;x.fill();
    x.beginPath();D.charge.forEach((p,i)=>{const X=px(p.t),Y=py(p.pct);i?x.lineTo(X,Y):x.moveTo(X,Y);});
    x.strokeStyle=cBlue;x.lineWidth=2.4;x.lineJoin='round';x.stroke();
    x.fillStyle=cBlue;D.charge.forEach(p=>{x.beginPath();x.arc(px(p.t),py(p.pct),3,0,7);x.fill();});
  }
  // x labels
  x.fillStyle=cMut;x.textAlign='center';x.textBaseline='top';
  const base=new Date(D.startMs[0],D.startMs[1],D.startMs[2],D.startMs[3],D.startMs[4],D.startMs[5]).getTime();
  for(let s=0;s<=dur;s+=7200){const X=px(s);const dt=new Date(base+s*1000);
    x.fillText(String(dt.getHours()).padStart(2,'0')+':'+String(dt.getMinutes()).padStart(2,'0'),X,T+ph+8);}
  // band
  const bc=document.getElementById('band');if(bc){const bx=bc.getContext('2d');
    const BW=bc.width,BH=bc.height;bx.clearRect(0,0,BW,BH);
    bx.fillStyle=cGrn+'40';bx.fillRect(0,8,BW,BH-16);
    const bbw=BW/bins.length;
    for(const b of bins){const frac=Math.min(1,b.awake_s/binS);
      if(frac>0.02){bx.fillStyle=cOr;bx.globalAlpha=.35+frac*0.65;
        bx.fillRect(b.i*bbw,8,Math.max(1,bbw*frac*1.3),BH-16);bx.globalAlpha=1;}}
    bx.strokeStyle=cGrn+'66';bx.lineWidth=1;bx.strokeRect(.5,8.5,BW-1,BH-17);
  }
}
draw();
let rt;addEventListener('resize',()=>{clearTimeout(rt);rt=setTimeout(draw,120);});
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--in', dest='inp', default='/tmp/battery-drain/analysis.json')
    ap.add_argument('--out', default=os.path.expanduser('~/Desktop/battery-drain-report.html'))
    a = ap.parse_args()
    d = json.load(open(a.inp))
    out = os.path.expanduser(a.out)
    open(out, 'w').write(build(d))
    print(f"Wrote {out} ({os.path.getsize(out):,} bytes)")


if __name__ == '__main__':
    main()
