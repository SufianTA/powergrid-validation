import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / 'gridwork-acpf/research/source_validation/catalog'))
from qualified_reader import main
raise SystemExit(main())
