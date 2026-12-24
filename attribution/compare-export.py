import runpy, sys
from pathlib import Path
folder=Path(__file__).resolve().parent / 'gridwork-acpf/research/source_validation/decomposition'
sys.path.insert(0,str(folder))
runpy.run_path(str(folder/'arena_pair.py'),run_name='__main__')
