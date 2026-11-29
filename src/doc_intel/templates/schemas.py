"""AnchorMap and TemplateIR contracts (docs/system-design.md § 4-5).

Phase 6 mapping and Phase 7 writers read these shapes; change them only with the docs.
"""

import re
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.json_schema import SkipJsonSchema

TemplateFormat = Literal["pptx", "docx", "xlsx"]
AnchorKind = Literal[
    "shape_text",
    "table_cell",
    "paragraph",
    "header_paragraph",
    "footer_paragraph",
    "content_control",
    "sheet_cell",
    "chart",
]
WriteMode = Literal[
    "replace_text", "replace_token", "fill_cell", "fill_table_rows", "fill_chart", "insert_chart"
]
ExpectedType = Literal[
    "text", "paragraphs", "bullet_list", "number", "currency", "percent", "date", "table", "chart"
]
# what a slot holds, set by the IR model from its placeholder and context (generic, no word lists)
SlotType = Literal[
    "currency", "number_count", "percentage", "date_period", "entity_name", "boolean", "free_text"
]
# extractive: copied verbatim from a quote; synthesis: written (summary, trend, observation) or
# computed from verified quotes; derived: an aggregate computed in code over a table's rows
FieldMode = Literal["extractive", "synthesis", "derived"]

MAX_ANCHORS = 400


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TableRef(_Strict):
    row: int  # 0-based; row 0 is the header row
    col: int  # 0-based
    header: str | None  # text of row 0 in this column


class ChartRef(_Strict):
    chart_type: str  # the XL_CHART_TYPE member name, e.g. "BAR_CLUSTERED"
    series: list[str]
    categories: int  # count


class Anchor(_Strict):
    anchor_id: str
    kind: AnchorKind
    path: list[str]
    text: str
    tokens: list[str]
    is_placeholder: bool
    table: TableRef | None = None
    # pptx only: shape centre as [x, y] percent of slide width/height, so the IR model can
    # pair a placeholder with the heading next to it
    pos: tuple[int, int] | None = None
    # the static heading or label next to this slot (card title, row label, column header)
    context: str | None = None
    # pptx only: "set.member" of the repeating card (identical containers) the shape sits in
    card: str | None = None
    # pptx only: a native category chart (kind "chart")
    chart: ChartRef | None = None
    # pptx only: about how many characters fit one token of this text box (box size and font)
    fit_chars: int | None = Field(None, ge=1)


class AnchorMap(_Strict):
    schema_version: Literal["1.0"] = "1.0"
    format: TemplateFormat
    anchors: list[Anchor]


class Constraints(_Strict):
    """Stored with exclude_none=True so the JSON matches the docs' TemplateIR JSON Schema."""

    max_chars: int | None = Field(None, ge=1)
    min_items: int | None = Field(None, ge=0)
    max_items: int | None = Field(None, ge=1)
    date_format: str | None = None
    unit: str | None = None
    allowed_values: list[str] | None = None
    token: str | None = None
    columns: list[str] | None = None


# a numbered slot's field_id: `receipt_date_2`, `category_2_amount`
SLOT_NUMBER = re.compile(r"_(\d{1,3})(?:_[a-z][a-z0-9]*)?$")


_UNSIGNED_OPS = ("count", "group_count", "lookup")  # no numeric column to take the sign of


class DerivationDraft(_Strict):
    """The binder's raw reply shape: fields only, checked for consistency after code fixes the op
    (`Derivation`)."""

    op: Literal[
        "sum",
        "diff",
        "count",
        "min",
        "max",
        "avg",
        "argmax",
        "argmin",
        "group_sum",
        "group_count",
        "lookup",
        "top",
    ]
    column: str
    minus: str | None = None  # diff: the column subtracted from `column`
    where: dict[str, str] = {}  # header -> required cell value
    tag: Literal["CR", "DR"] | None = None  # keep only cells tagged so
    group_by: str | None = None  # group_sum, group_count: the label column
    group_sep: str | None = None  # the label is the cell text before its first sep
    top_n: int | None = Field(None, ge=1)
    # group_sum, group_count, top: the k-th largest group or row; set by code from the slot number
    rank: int | None = Field(None, ge=1)
    # top, argmax, argmin, lookup: the header whose cell the slot takes (default `column`)
    pick: str | None = None
    filter: Literal["non_null", "positive", "negative"] | None = None  # rows kept by `column`
    exclude_rows: list[str] = []  # row ids left out (printed total rows)


class Derivation(DerivationDraft):
    """An aggregate over one source table's rows (ADR-018), computed by code, never by the LLM."""

    @model_validator(mode="after")
    def _consistent(self) -> "Derivation":
        grouped = self.op in ("group_sum", "group_count")
        if (self.group_by is None) == grouped:
            raise ValueError("group_by is required for group_sum and group_count and only for them")
        if self.minus is not None and self.op != "diff":
            raise ValueError("minus is only for diff")
        if self.group_sep is not None and not grouped:
            raise ValueError("group_sep is only for group_sum and group_count")
        if self.rank is not None and not (grouped or self.op == "top"):
            raise ValueError("rank is only for group_sum, group_count and top")
        if self.pick is not None and self.op not in ("top", "argmax", "argmin", "lookup"):
            raise ValueError("pick is only for top, argmax, argmin and lookup")
        if self.op == "lookup" and not self.where:
            raise ValueError("lookup needs a where")
        if self.filter in ("positive", "negative") and self.op in _UNSIGNED_OPS:
            raise ValueError("a sign filter needs a numeric aggregate")
        if self.op == "diff" and self.minus is None and self.tag is not None:
            raise ValueError("diff without minus uses both tags: no tag filter")
        return self


class StatusBand(_Strict):
    """One band of a template's status key: `meets` the reference, a gap `within` `pct` percent of
    it, or a gap `beyond` `pct` percent."""

    label: str = Field(min_length=1, max_length=60)
    test: Literal["meets", "within", "beyond"]
    pct: float | None = None


class StatusRule(_Strict):
    """A status cell's key (Phase 37): its label is computed from the row's verified `actual`
    against its `target` cell (field ids), never guessed."""

    target: str
    actual: str
    bands: list[StatusBand] = Field(min_length=2)

    @model_validator(mode="after")
    def _one_meets(self) -> "StatusRule":
        if sum(b.test == "meets" for b in self.bands) != 1:
            raise ValueError("a status rule has exactly one meets band")
        return self


class IRField(_Strict):
    field_id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    anchor_id: str
    section_path: list[str]
    label: str = Field(min_length=1, max_length=120)
    description: str = Field(max_length=500)
    expected_type: ExpectedType
    # an IR stored before Phase 30 reads None; ir_builder.slot_type derives it from expected_type
    slot_type: SlotType | None = None
    mode: FieldMode = "extractive"  # an IR stored before Phase 19 reads as extractive
    required: bool
    write_mode: WriteMode
    constraints: Constraints
    # copied from the anchor by code in build_ir; hidden from the LLM schema
    context: SkipJsonSchema[str | None] = None
    card: SkipJsonSchema[str | None] = None
    # a soft length hint for the extraction prompt, never a constraint or a warning
    fit_chars: SkipJsonSchema[int | None] = None
    # mode == "derived": the aggregation, from the template or bound at mapping time; the IR
    # builder only classifies the mode
    derivation: SkipJsonSchema[Derivation | None] = None
    # a status cell under a template status key, set by code in build_ir (Phase 37)
    status_rule: SkipJsonSchema[StatusRule | None] = None


class IRDraft(_Strict):
    """The only shape the LLM produces; ids and version are set by code."""

    fields: list[IRField] = Field(min_length=1)


class TemplateIR(IRDraft):
    schema_version: Literal["1.0"] = "1.0"
    template_id: uuid.UUID
    version: int = Field(ge=1)
    format: TemplateFormat


TEXT_KINDS: frozenset[str] = frozenset(
    {
        "shape_text",
        "paragraph",
        "header_paragraph",
        "footer_paragraph",
        "content_control",
        "table_cell",
    }
)
# replace_token also needs non-empty anchor tokens; fill_table_rows also needs table row 1, col 0.
WRITE_MODE_KINDS: dict[str, frozenset[str]] = {
    "replace_text": TEXT_KINDS,
    "replace_token": TEXT_KINDS,
    "fill_cell": frozenset({"table_cell", "sheet_cell"}),
    "fill_table_rows": frozenset({"table_cell"}),
    "fill_chart": frozenset({"chart"}),
    "insert_chart": frozenset({"shape_text"}),
}
