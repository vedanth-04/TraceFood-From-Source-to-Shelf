from datetime import datetime
from uuid import UUID
from decimal import Decimal
from typing import Annotated, Literal, Generic, TypeVar
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime, model_validator

Amount = Annotated[Decimal, Field(gt=0, max_digits=20, decimal_places=6, allow_inf_nan=False)]
ID = Annotated[int, Field(gt=0)]
Name = Annotated[str, Field(min_length=1, max_length=200)]


class Record(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Participant(Record):
    kind: Literal['FARM', 'FACILITY', 'RETAILER']
    facility_type: Literal['FACTORY', 'WAREHOUSE', 'BOTH'] | None = None
    name: Name
    city: Name
    state: Name
    postal_code: Annotated[str, Field(pattern=r'^\d{6}$')]
    contact: Name

    @model_validator(mode='after')
    def subtype(self):
        if (self.kind == 'FACILITY') != (self.facility_type is not None):
            raise ValueError('Facility subtype required only for facilities')
        return self


class Product(Record):
    name: Name
    category: Name
    kind: Literal['RAW', 'FINISHED']
    canonical_unit: Literal['kg', 'litre', 'bottle', 'packet', 'item']
    net_weight_kg_per_unit: Amount | None = None


class RawBatch(Record):
    product_id: ID
    created_by_participant_id: ID
    initial_quantity: Amount
    produced_at: AwareDatetime
    expires_at: AwareDatetime | None = None


class Transfer(Record):
    batch_id: ID
    source_id: ID
    destination_id: ID
    quantity: Amount
    unit_price: Amount
    transferred_at: AwareDatetime


class Input(Record):
    input_batch_id: ID
    quantity_used: Amount


class Manufacture(Record):
    facility_id: ID
    recipe_id: ID
    output_quantity: Amount
    produced_at: AwareDatetime
    expires_at: AwareDatetime
    inputs: Annotated[list[Input], Field(min_length=1, max_length=100)]

    @model_validator(mode='after')
    def unique_inputs(self):
        if len({i.input_batch_id for i in self.inputs}) != len(self.inputs):
            raise ValueError('Duplicate input batch')
        return self


class Offer(Record):
    product_id: ID
    participant_id: ID
    batch_id: ID | None = None
    observed_at: AwareDatetime
    unit_price: Amount
    price_basis: Literal['RETAIL_OFFER'] = 'RETAIL_OFFER'


class ParticipantResult(Participant):
    id: int
    code: str


class ProductResult(Product):
    id: int


class BatchResult(RawBatch):
    id: int
    code: str


class TransferResult(Transfer):
    id: int
    code: str
    total_amount: Decimal
    assistant_request_id: UUID | None = None


class EventResult(BaseModel):
    id: int
    facility_id: int
    output_batch_id: int
    recipe_id: int
    produced_at: AwareDatetime


class ManufactureResult(BaseModel):
    batch: BatchResult
    event: EventResult


class OfferResult(Offer):
    id: int


class RecipeResult(BaseModel):
    id: int
    code: str
    version: int
    output_product_id: int
    reference_output_quantity: Decimal
    shelf_life_hours: int


T = TypeVar('T')


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


class InventoryResult(BaseModel):
    batch_id: int
    participant_id: int
    unit: str
    quantity: Decimal
    eligible_quantity: Decimal


class InventoryList(BaseModel):
    items: list[InventoryResult]
