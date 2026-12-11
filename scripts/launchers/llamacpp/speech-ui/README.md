# llama.cpp UI patches

Indexed with the other upstream responses: [notes/UPSTREAM-INDEX.md](../../../../notes/UPSTREAM-INDEX.md).

The patch set targets `frameworks/llm/llamacpp/source/ui/apps/chat`:

- [workspace-speech-additions.patch](workspace-speech-additions.patch) adds the settings panel and type declarations.
- [speech_ui.patch](speech_ui.patch) connects the existing UI components to workspace speech.

From the llama.cpp checkout, apply the additions patch first and `speech_ui.patch` second. Skip either patch if it is already applied.

From that source directory, install dependencies, check, and build with the default JS toolchain
(see [defaults](../../../config/notes/DEFAULTS.md)), with `LLAMA_UI_OUT_DIR` set to
`<repo>/frameworks/llm/llamacpp/additions/speech-ui` for the build.

The gateway serves the output from `frameworks/llm/llamacpp/additions/speech-ui`. Rebuilding does not update backend binaries or models.
