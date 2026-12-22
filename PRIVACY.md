# Privacy

- sf-test-plan makes no network connections. The command-line tool reads the files you name (with `check --scripts`, every compiled script in the folders you name and their subfolders, whose log texts it prints and, with `--verbose` or `--log`, records) and writes only the files it says it writes (the page or its style and script files, a results file, a marks file, a rule file, a starter plan, a shared New Game+ plan and its order file, your own plan when you run `edit` with `--write`, and the log file when you ask for one).
- The page loads nothing from the internet: its style and script are inside the file. It keeps your marks and notes in your browser's local storage for that page, and nowhere else. Export writes them to a file on your computer; nothing is sent anywhere.
- Notes you type go into exported marks files and results files. Leave out anything you don't want to share before you send those files to someone.
