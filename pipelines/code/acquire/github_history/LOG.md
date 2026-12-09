# LOG: code/acquire/github_history

- 2026-11-15 handed over from session 623cf627; pilot 961/1,000 repos ok.
- 2026-11-30 raw smart-HTTP mode (index-pack moved to phase 2): login CPU 8 cores throttled -> 3-5 cores, 3k -> 28k repos/h on big repos; verified identical commit/PR rows on 5 repos.
- 2026-11-30 HTTP 403 "disabled" no longer counted as auth failure; fdriver cpu-exit 400 -> 520 s.
- 2026-12-01 per-host list partitions (PARTS): login05 Lustre create spikes (p90 70 ms) had halved its rate; 26k -> 37k repos/h overall.
- 2026-12-01 ghh_gapfill.sh: B lists fill the ~30 h gaps while the resolver builds phase A lists.
- 2026-12-02 serial slots follow gapfill logs (they had idled since v5a_04).
- 2026-12-02 one stderr handle per driver (login07 Lustre open/create spikes, driver 40% in D state).
- 2026-12-03 ghh_handover.sh: stop a gap-fill B list as soon as the next phase A list is built (priority to phase A).
- 2026-12-03 handover worked (03:18-03:28, v5a_05 ran 13 h); hosts then idled 30 min -> ghh_cycle.sh restarts gapfill + handover for every phase A list.
- 2026-12-03 fdriver restarts: done records read from this list's first record on (seen_offsets.json, was a full scan of all done files, ~2 min); drain capped at GHH_DRAIN_MAX=240 s (was up to 15 min), leftover workers SIGTERM/SIGKILL and claims released. Tested in a separate out dir, deployed db57bcfe.
- 2026-12-04 seen set limited to the current list's names; first start of a list writes run_<host>/seen_cache/<list>.txt + done-file sizes, later starts read cache + tails (first deploy started at the list's first record, but a few v7b_002 names appear early in the done files, so login01 still read 33.7M lines). Drain cap worked on login01 (drain_cut released 9 at 240 s). Deployed 87a49d51.
- 2026-12-04 FDONE race: when list_v5a_06 was built (18:43Z) the handover wrote FDONE for ghseqm, but ghh_cycle.sh started the next gap filler at once and it took FDONE on login01/05/07 (ghseqm polls every 10 min, gapfill every 5), so phase A ran on login02 alone for 4 h. ghh_gapfill.sh now leaves FDONE alone while ghseqm waits for a built list; ghh_racefix_20261204.sh stopped the B loops on the three hosts, wrote FDONE and restarted the cycles.
- 2026-12-06 second FDONE race (list_v5a_07, login01/02): ghseqm was still in its 30 min "waiting to be built" sleep when the list appeared, so the gap filler did not see it as waiting and took FDONE. ghh_gapfill.sh now also defers in that state; ghh_handover_now_20261206.sh stops a running B list on its host and writes FDONE. First hand-over after the fix (list_v5a_08, 2026-12-07 14:47-14:51Z) switched all four hosts without intervention, and back to B at 23:43-23:50Z.
- 2026-12-06 ghh_serial.sbatch: per-slot stop file SERIAL_STOP_s<SLOT>, used to lend a serial slot to the HF uploader.
- 2026-12-09 hand-over to list_v5a_09: B stopped within 5 min of the build, but ghseqm was still in its 30 min sleep, so the hosts would have idled about 20 min. The sleep was ended by hand (start 02:27Z instead of 02:42-02:46Z); ghh_handover.sh now ends it itself after writing FDONE.
