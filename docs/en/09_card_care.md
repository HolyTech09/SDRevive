# 9. Card care: check, test and repair

[Español](../articulos/09_cuidar_tarjeta.md) · **English**

## Problem

A camera that suddenly says «Cannot write to this card», or stops recording after a minute, can
have very different causes, and each one calls for something else:

| Cause | What you see | What helps |
|---|---|---|
| File system left half-written (power cut or card pulled out) | FAT marked «dirty», FAT copies differ | fix it (chkdsk) |
| Windows read-only lock | Windows will not write or delete | clear the attribute |
| Worn-out card: the flash no longer holds data in some areas | read or write errors from some point on | replace it |
| Card that locked itself at the end of its life | stays read-only even after clearing the attribute | replace it |
| Fake card: claims more than it stores | what is written past its real size is lost or overwrites the start | use it only at its real size |
| Card too slow for video | the camera stops recording even though the card is healthy | a faster one |

Before this section, the application only rescued the contents. The «Revisar tarjeta» (Card care)
section (`recuperador/core/salud_tarjeta.py`) tells these causes apart and, when there is a fix,
applies it.

## Non-negotiable

It is the only part that writes to a card. Four locks, all in the engine and not in the UI:

1. **Removable disks only** (`comprobar_apta`): never the Windows disk or an internal one. The job
   asks Windows again for the disk by its number and size (`trabajos.trabajo_tarjeta`): what the
   UI sends is not enough.
2. **A complete copy of the card as it is now** (`exigir_copia`): the `.img` copy from «Rescatar
   fotos» must exist, be the same size and have a finished map; its **whole index** must be
   identical to the card's (`regiones_indice`: first and last MiB and, for each volume, the boot
   sector, the FATs and the root folder; in exFAT, also the allocation bitmap), and 128 sectors
   spread over the whole copy (at least one with content) must match (`copia_completa`). Comparing
   the whole index is what catches an **old copy**: if new photos were taken after copying, the FAT
   is no longer the same even if the new data falls far from any sample. Before, only 32 loose
   sectors were compared (on a 32 GB card, one every ~1 GB), and Monday's copy let the card be
   formatted with Tuesday's photos on it; the security audit found it and
   `test_copia_vieja_no_vale_si_la_tarjeta_tiene_fotos_nuevas` covers it.
   After one of its own operations the card no longer matches the copy; to be able to go on (test,
   then format) a seal with the hash of that same index as it was left is stored next to the copy
   (`sellar`). If any file is then written, deleted or moved, the index changes and the seal no
   longer holds (before, the hash covered only the first and last MiB, which after formatting with
   4 MiB alignment almost never change).
3. **What could not be copied, separately.** If the copy has zones that could not be read, writing
   to the card removes the last chance to read them with another reader. An explicit yes that says
   how much is missing is required (`CopiaConHuecos`, «Sí, aunque falten 3.2 MB»: yes, even though
   3.2 MB are missing).
4. **Confirmation** in the UI, stating what will be erased.

«Revisar» (Check) only reads and needs none of this.

## Write test

The same idea as H2testw and F3: write the whole card and read it back. Each 1 MiB block carries a
header with a marker and **its own position**, plus filler that depends on it (`patron`). On
reading:

- if the block comes back unchanged, that area stores data correctly;
- if the block of **another** position comes back, the card is one of the fakes that «wrap
  around»: whatever is written past its real size lands at the start again. The real size is the
  greatest common divisor of the distances between the requested position and the one returned;
- if the write was accepted but zeros or garbage come back from some point on, and everything
  before is fine, it is one of the fakes that drop what does not fit;
- if the write itself fails eight times in a row, the card stopped accepting data at that point
  (worn out), which is what the camera sees when it stops recording.

Everything is written before anything is read: if each block were read right after writing it, a
wrap-around fake would return it correctly from its cache and it would go unnoticed.

Each test also carries a **random mark** in the header of its blocks (`patron(…, sesion)`). Before
formatting and sealing, a few blocks are read and must carry that mark (`_sigue_siendo_la_probada`):
if another card was put in the same reader halfway through an hours-long test (Windows gives it the
same disk number), nothing is formatted or sealed. diskpart's commands go through its standard
input, with no script in `%TEMP%` that another program could change.

The speed that matters for video is the **sustained** one: the minimum over 32 MiB stretches, not
the average. It is compared with what a camera needs (about 2 MB/s for a compact in VGA or HD,
6 MB/s Full HD, 30 MB/s 4K), which is what the SD standard's speed classes measure (class 4 =
4 MB/s, class 10 = 10 MB/s, U3 = 30 MB/s).

The **quick** test writes a sample: the first and last 16 MiB, every power of two and its
neighbours (where fakes usually wrap around) and 256 spread blocks. It finds fakes in seconds,
but does not see a small worn area or measure sustained speed.

Before the test, `diskpart clean` runs: with no mounted volumes, Windows allows writing every
sector of the physical disk. At the end the card is formatted (if fake, only at its real size);
if almost nothing stores correctly, it is not formatted and the user is told.

## Format

`guion_formato` produces the diskpart commands: clear read-only, `clean`, one primary partition
aligned to 4 MiB (cards erase in blocks of that order) and FAT32 up to 32 GB or exFAT above, as the
SD standard asks for SDHC and SDXC. The label is cleaned to 11 characters.

## Check (read-only)

`diagnosticar` asks Windows whether it sees the card as read-only, measures reading 64 MiB from
the middle, and reads the file system with the same code as recovery
(`sistema_archivos.localizar_particiones`, `_parametros`): on FAT32, the «clean shutdown» bit of
FAT entry 1 and how many sectors differ between the two FAT copies; on exFAT, the `VolumeDirty`
flag. Given the copy, it adds up the sectors its map marks as unreadable.

## Verification

`tests/test_salud_tarjeta.py` (23 tests) uses simulated cards with a fake clock:

| Case | What is checked |
|---|---|
| healthy, 20 MB/s | 0 failures, full size, 20 MB/s average and sustained, «sana» (healthy), fine for Full HD and not for 4K |
| wrap-around fake (256 MiB storing 64), full and quick | detects repeats and the exact real size, «falsa» (fake) |
| fake that drops what does not fit (128 storing 40) | exact real size, «falsa» |
| stops accepting writes at 100 MiB | where it stopped and how many MiB, «dañada» (damaged), not «falsa» |
| a single bad block | «dañada», not «falsa» |
| 1.2 MB/s | «lenta» (slow), «too slow to record video» |
| no copy, copy of another card, unfinished copy | nothing is written |
| formatting seals and allows going on; if the card changes, the seal no longer holds | |
| Windows disk disguised as removable by the UI | not touched |
| FAT32 healthy, dirty and with differing FAT copies | the three are told apart |
| check | never calls write |

## What was not measured

The test has not yet been run on a real fake card nor compared with H2testw or F3 on the same
card. chkdsk and diskpart belong to Windows: here only the commands sent to them are checked.
