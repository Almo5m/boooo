"""الاستخدام (والبوت واقف): python -m tools.restore_backup backup.json.gz"""
import sys
from pathlib import Path

from database import init_db
from bot.backup import restore_backup

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    init_db()
    print(f"اترجع {restore_backup(Path(sys.argv[1]).read_bytes())} صف.")
