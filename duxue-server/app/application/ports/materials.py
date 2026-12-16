from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    model_validator,
)


class MaterialRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    ref_type: Literal["artifact", "attachment"]
    ref_id: UUID
    version: StrictInt | str
    anchor_id: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def check_version(self):
        if self.ref_type == "artifact":
            if type(self.version) is not int or not 1 <= self.version <= 2147483647:
                raise ValueError("需要指定产物版本")
        elif not (
            isinstance(self.version, str)
            and len(self.version) == 64
            and all(c in "0123456789abcdef" for c in self.version)
        ):
            raise ValueError("需要指定图片摘要")
        return self

    def wire(self):
        return self.model_dump(mode="json", exclude_none=True)


MaterialRefs = Annotated[
    list[MaterialRef],
    Field(max_length=12),
    AfterValidator(lambda refs: list(dict.fromkeys(refs))),
]
