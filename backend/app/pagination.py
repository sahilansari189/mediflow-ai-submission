from typing import Annotated

from fastapi import Query

Limit = Annotated[int, Query(ge=1, le=250)]
Offset = Annotated[int, Query(ge=0)]
