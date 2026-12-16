# E6: AVCHD (.MTS) and MPEG-TS (.TS) video on cards

[Español](README.md) · **English**

Measures how the app (`recuperador/core/recuperacion.py`, sized by `firmas._tam_ts`)
recovers video from AVCHD cameras (192-byte packets) and plain 188-byte MPEG-TS.

| File | What it does |
|---|---|
| `e6_mts.py` | Makes 4 s clips with the app's ffmpeg (H.264 + AC-3 in M2TS; H.264 + AAC in TS), puts them on synthetic FAT32 cards (free space full of random leftovers) and calls `recuperar`. |
| `resultados/e6.csv` | One row per clip and scenario: status, bytes and frames recovered (MD5 of every frame) and whether an OK was false. |
| `resultados/e6_antes.csv` | The same with both fixes turned off (`--sin-arreglos`), for comparison. |
| `resultados/e6_cortes.csv` | Of the points where a clip can be cut (sector or cluster edge falling between two packets), how many decode whole without a single complaint. |

```powershell
python e6_mts.py            # ~2 min
python e6_mts.py --sin-arreglos --muestra 0 --salida resultados/e6_antes.csv
```

Scenarios: intact; deleted; in three pieces (live and deleted); end in an unreadable zone;
FAT and directory wiped; three clips back to back; three clips back to back that end exactly
on a cluster edge (`seguidos_justos`). The `_limpio(a)` ones cut the clip at a point where the
beginning decodes without a complaint: the worst case.

## Results (with both fixes)

| Scenario | MTS: OK / PARTIAL | TS: OK / PARTIAL | False OKs |
|---|---|---|---|
| intact, deleted, no index | 3 / 0 | 3 / 0 | 0 |
| in pieces, live (8 cuts) | 8 / 0 | 8 / 0 | 0 |
| in pieces, deleted (8 cuts) | 0 / 8 | 0 / 8 | 0 |
| unreadable end (8 cuts) | 0 / 8 | 0 / 8 | 0 |
| three back to back (with and without index) | 6 / 0 | 6 / 0 | 0 |
| three back to back, exact (with and without index) | 6 / 0 | 6 / 0 | 0 |
| unreadable end, clean cut | 0 / 8 | 0 / 2 | 0 |
| in pieces live, clean cut (4 KB) | 3 / 0 | — | 0 |
| in pieces deleted, clean cut (4 KB) | 0 / 3 | — | 0 |
| in pieces no index, clean cut (4 KB) | 3 / 0 | — | **3** |

Before the fixes (`e6_antes.csv`): 23 false OKs out of 97 clips and 8 not found. The three
«exact» back-to-back clips came out as **one** OK file with all 300 frames and the other two
were not found; and the 16 clean-cut cases with an index or an unreadable zone came out OK
(false).

Clean cuts (`e6_cortes.csv`): 2 of 60 sector edges in MTS (3.3 %), 2 of 58 in TS (3.4 %),
2 of 60 4 KB cluster edges in MTS; 0 of 15 32 KB edges in MTS.

**Reading.**

- A TS stream does not say how long it is. When two clips sit together without a byte in
  between, they are now split where the continuity counters jump (the PAT and at least one
  other stream, on a sector edge).
- Cut exactly between two packets, the beginning of a clip plays without a glitch. It is no
  longer OK if an unreadable zone starts right after it, or if the card's index (even a
  deleted entry) says the file was longer; with a live chain, the chain is followed and the
  clip comes out whole.
- Limit: with no index and no unreadable zone there is no way to know the end is missing; it
  happens at about 3 in 100 cut points.
