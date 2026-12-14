# Potato AI Studio

This is the GitHub repository for the Potato AI Studio desktop project.

## Import the complete source

The ChatGPT GitHub connection can commit text files but cannot transfer the local binary ZIP directly into GitHub. A one-step local importer has been added.

1. Download `PotatoAI-Studio-Source.zip` from the ChatGPT conversation.
2. Clone this repository to your Windows PC (or open its existing local clone).
3. Place `PotatoAI-Studio-Source.zip` in the repository root, beside `IMPORT_POTATO_AI_STUDIO.bat`.
4. Double-click `IMPORT_POTATO_AI_STUDIO.bat`.
5. The script extracts all project source into `PotatoAI-Studio/`, stages it, commits it, and pushes to the public `main` branch.

Requirements: Git for Windows installed and signed in for `git push`.

## Build on Windows

After the source import completes:

1. Open `PotatoAI-Studio/`.
2. Run `INSTALL_DEPENDENCIES.bat`.
3. Run `BUILD_EXE.bat`.

## What's included

The source package contains the Python backend, app reasoning engine, React frontend, Electron desktop shell, training scripts, dataset manifests, training logs, model cards, evaluation tools, tests, and Windows build scripts.

## Model weights and API keys

The source archive does not contain the base GGUF model weights or the Adapter 0.2 binary. It includes the training code and records, not those trained binary weights. The supported local base-model inference path does not need an API key, but downloading model weights requires an internet connection.

Training metadata identifies Qwen3.5 9B as the teacher and Qwen3.5 4B as the adapter base; it does not establish Fable/Claude as the teacher.
