import sys

if __name__ == "__main__":
    if sys.argv[1:] == ["--native-folder-picker"]:
        import json
        from apps.api.native_folder_picker import choose_folder
        sys.stdout.reconfigure(encoding="utf-8")
        print(json.dumps({"path": choose_folder()}, ensure_ascii=False))
    else:
        from apps.desktop.backend.runner import main
        main()
