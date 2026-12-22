import json
from dataclasses import asdict
from hashlib import sha256
from uuid import uuid4

from elasticsearch import AsyncElasticsearch
from elasticsearch.helpers import async_bulk
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.guardrails.untrusted_content import display_text
from app.models.catalog import Restaurant
from app.search.elasticsearch import dish_alias, restaurant_alias
from app.search.projections import catalogue_documents

MAPPING_VERSION = 1
NAME = {"type": "text", "fields": {"exact": {"type": "keyword", "normalizer": "folded"}}}
KEYWORD = {"type": "keyword"}
SETTINGS = {
    "number_of_shards": 1,
    "number_of_replicas": 0,
    "analysis": {
        "normalizer": {"folded": {"type": "custom", "filter": ["lowercase", "asciifolding"]}}
    },
}
RESTAURANT_FIELDS = {
    "restaurant_id": KEYWORD,
    "restaurant_name": NAME,
    "city": KEYWORD,
    "cuisine": NAME,
}
DISH_FIELDS = RESTAURANT_FIELDS | {
    "dish_id": KEYWORD,
    "dish_name": NAME,
    "veg_type": KEYWORD,
    "jain_friendly": {"type": "boolean"},
    "declared_allergens": KEYWORD,
    "spice_level": {"type": "integer"},
    "price_paise": {"type": "long"},
    "rating": {"type": "float"},
    "preparation_minutes": {"type": "integer"},
    "is_available": {"type": "boolean"},
}


async def existing_alias(client: AsyncElasticsearch, alias: str) -> list[str]:
    if not await client.indices.exists_alias(name=alias):
        return []
    return sorted((await client.indices.get_alias(name=alias)).body)


async def rebuild_indexes(
    db: AsyncSession, client: AsyncElasticsearch, settings: Settings
) -> dict[str, int | bool]:
    # Serialize alias swaps from concurrent invocations on the same catalogue database.
    await db.execute(select(func.pg_advisory_xact_lock(60231272)))
    documents = await catalogue_documents(db)
    dishes = {doc.dish_id: asdict(doc) for doc in documents}
    # Include restaurants with no menu rows as well.
    restaurants = {
        row.id: {
            "restaurant_id": row.id,
            "restaurant_name": display_text(row.name),
            "city": row.city,
            "cuisine": row.cuisine,
        }
        for row in await db.scalars(select(Restaurant).order_by(Restaurant.id))
    }
    batches = (
        (dish_alias(settings), DISH_FIELDS, dishes),
        (restaurant_alias(settings), RESTAURANT_FIELDS, restaurants),
    )
    actions = []
    unchanged = True
    for alias, fields, rows in batches:
        digest = sha256(json.dumps([MAPPING_VERSION, rows], sort_keys=True).encode()).hexdigest()
        old = await existing_alias(client, alias)
        if len(old) == 1:
            metadata = (await client.indices.get_mapping(index=old[0]))[old[0]]["mappings"]
            if metadata.get("_meta", {}).get("digest") == digest and (
                await client.count(index=old[0])
            )["count"] == len(rows):
                continue
        unchanged = False
        index = f"{alias}-v{MAPPING_VERSION}-{uuid4().hex[:12]}"
        await client.indices.create(
            index=index,
            settings=SETTINGS,
            mappings={"dynamic": "strict", "properties": fields, "_meta": {"digest": digest}},
        )
        await async_bulk(
            client,
            ({"_index": index, "_id": key, "_source": row} for key, row in rows.items()),
            raise_on_error=True,
            chunk_size=300,
        )
        await client.indices.refresh(index=index)
        if (await client.count(index=index))["count"] != len(rows):
            raise RuntimeError("Index count verification failed before alias switch")
        actions.extend({"remove": {"index": old_index, "alias": alias}} for old_index in old)
        actions.append({"add": {"index": index, "alias": alias}})
    if actions:
        await client.indices.update_aliases(actions=actions)
    return {"restaurants": len(restaurants), "dishes": len(dishes), "unchanged": unchanged}
