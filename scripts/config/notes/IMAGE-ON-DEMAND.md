# Images on demand

- Launch: `bat/windows/browser/launch_kobold.bat --image-on-demand`.
- Covers its new servers. Refuses occupied ports. Existing standalone launch policies stay unchanged.

| Phase | Kobold | TTS | Image model |
| --- | --- | --- | --- |
| Conversation | Loaded | Loaded | Unloaded |
| Image session | Loaded | Unloaded | Loaded |

- First image POST drains conversation work, unloads TTS and loads Nova. Further images reuse it.
- First text/speech POST finishes image work, unloads Nova and loads TTS. Health/config/model-list requests do not trigger swaps.
- Native model APIs handle ordinary swaps. Servers/proxies remain running. Only an unresponsive owned sd.cpp control API can require restart. Busy work is not canceled.
- Public/native ports: Kobold 5001/5002, AudioCpp 8888/8889, sd.cpp 1234/1235. Use the public endpoints for coordination. Direct native calls bypass it.
- Model-management bodies pass through without remapping or schema changes. One in-process coordinator covers switching.

## Launcher exit stops owned

- Launcher exit stops owned servers. Preserve unrelated existing sessions.

## Configuration ownership

- Python coordinator/policy: [image_on_demand.py](../../launchers/runtime/image_on_demand.py), [configuration](../shared/image_on_demand.py). Runtime defaults remain in [launcher_base.py](../launcher_base.py), [launcher_speech.py](../launcher_speech.py) and native model configs.
- New coordination logs use the shared component log root. Historical probe results remain unchanged.
- Prior functionality/timings apply to their recorded versions and models. Future model/driver/native API changes require explicit verification.
- [Test rules](../../tests/README.md), [pending checks](../../../notes/TODO.md).
