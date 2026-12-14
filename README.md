# Potato AI Studio

Potato AI Studio is a Windows desktop AI assistant project. The intended release build combines a Python backend and reasoning brain, a React user interface, and an Electron desktop shell.

## Source package

The complete source package is prepared separately as `PotatoAI-Studio-Source.zip`. It contains the app source, brain/reasoning code, training scripts and dataset manifests, training/evaluation records, frontend, Electron shell, tests, and Windows setup/build scripts.

**Repository status:** the source files have not yet been committed to this repository. The temporary `IMPORT_POTATO_AI_STUDIO.bat` helper has been removed as requested. To add the prepared source package from a Windows clone:

1. Download `PotatoAI-Studio-Source.zip` from the ChatGPT conversation.
2. Extract it into the cloned repository's root folder. It creates `PotatoAI-Studio\`.
3. In PowerShell, from the repository root, run:

```powershell
git add PotatoAI-Studio
git commit -m "Add complete PotatoAI Studio desktop source"
git push origin main
```

## Build on Windows

After the source folder is present:

1. Open `PotatoAI-Studio\`.
2. Run `INSTALL_DEPENDENCIES.bat`.
3. Run `BUILD_EXE.bat`.

## Model weights

The source package includes training code, manifests, metadata, and records. It does **not** include the base GGUF model weights or the Adapter 0.2 binary. Training metadata identifies Qwen3.5 9B as the teacher and Qwen3.5 4B as the adapter base.
