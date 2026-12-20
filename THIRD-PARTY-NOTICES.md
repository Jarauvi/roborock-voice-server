# Third-party software and model notices

The MIT license in [`LICENSE`](LICENSE) applies to original Roborock Voice
Server code and documentation. It does not relicense third-party packages,
binaries, or voice models. Those components remain under their own licenses.

The project installs these direct Python dependencies from `requirements.txt`:

| Component | License / notice |
| --- | --- |
| `aiohttp` | Apache-2.0; see the [upstream license](https://github.com/aio-libs/aiohttp/blob/master/LICENSE.txt). |
| `aiomqtt` | BSD-3-Clause; see the [upstream project](https://github.com/empicano/aiomqtt). |
| `imageio-ffmpeg` | [BSD-2-Clause wrapper](https://github.com/imageio/imageio-ffmpeg/blob/main/LICENSE). Platform wheels may also contain an FFmpeg executable, which has its own license and build configuration; retain and check its accompanying notices when redistributing it. |
| `pycryptodome` | BSD-2-Clause and public-domain components; see the [upstream license details](https://www.pycryptodome.org/src/license). |
| `python-roborock` | Apache-2.0; see the [upstream project](https://github.com/Python-roborock/python-roborock). |
| `piper-tts` 1.9.2 | GPL-3.0-or-later; see [Piper's licensing notes](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md) and [license file](https://github.com/OHF-Voice/piper1-gpl/blob/main/COPYING). |

Piper is installed as a runtime dependency and imported by the local speech
renderer. If you redistribute an installation or container containing Piper,
meet Piper's GPL obligations as well as preserving this project's MIT notice.
Dependencies of the selected package versions and the Docker base image may
carry additional notices; check the exact build contents before redistributing
a container.

## Voice models

Piper voice models are downloaded separately and are not included in this
repository. Each model has its own license and model card. In particular,
upstream notes that the `en_US-lessac-medium` voice uses the Lessac Blizzard
2013 corpus, whose terms limit use to research and speech-technology exploration
and exclude commercial use. Check the `MODEL_CARD` for the exact downloaded
model; retrained copies may have different provenance and terms. See [Piper's
voice licensing guide](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md).

Other hosted speech or AI services are governed by their providers' terms.
