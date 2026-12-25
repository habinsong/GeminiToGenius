"""python3 -m ai_smell 로 실행한다."""
import sys

from .cli import main
from .textutil import utf8_output

utf8_output()
sys.exit(main())
