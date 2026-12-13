# E5: how much treble is invented for 8 kHz sound

[Español](README.md) · **English**

Experiment E5 of [article 5](../../docs/en/05_audio_bandwidth_extension.md): measures the treble
that `agudos.extender` invents for real camera videos recorded at 8 kHz, during speech and in
pauses, in the previous and the current version.

| File | What it does |
|---|---|
| `e5_agudos.py` | Decodes the sound (first 300 s) with the «Limpiar el sonido» filters, extends it with both versions and measures 4-8 kHz and 8-14 kHz relative to 1-3.8 kHz, in speech frames and in pauses. |
| `resultados/e5_niveles.csv` | 3 videos from a Nikon (640×480, 8 kHz 8-bit sound). |

```powershell
python e5_agudos.py VIDEO1.avi VIDEO2.avi VIDEO3.avi --salida resultados/e5_niveles.csv
```

**Privacy.** The videos are read locally and are not in the repository. Only numbers and
generic names (`video_1`…) go into the CSV.

## Results

dB relative to 1-3.8 kHz (what was actually recorded); the last column compares the hiss in pauses
with speech:

| Version | 4-8 kHz, speech | 8-14 kHz, speech | 4-8 kHz, pauses | Pause hiss vs speech |
|---|---|---|---|---|
| Previous (−12 dB/oct, up to 14 kHz) | −11.3 to −12.0 | −20.1 to −21.0 | −11.3 to −12.9 | −22.0 to −32.0 |
| Current (−24 dB/oct, up to 10 kHz, gate) | −20.8 to −21.5 | −41.0 to −41.8 | −21.5 to −24.3 | −31.4 to −43.6 |

The previous version, listened to on one of these videos, sounded overdone (one listener: the
owner of the videos). The current one lowers invented speech treble and pause hiss by about 10 dB,
and invents nothing above 10 kHz. The gate only closes in real pauses (30 dB or more below loud
speech); in these videos the pauses carry room noise and almost always stay above that, so most of
the hiss reduction comes from the −24 dB slope. That it sounds better is not measured with
listeners; that is why it is off in Mejorar unless asked for.
