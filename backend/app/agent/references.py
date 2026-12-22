from app.agent.constraints import ordinal, words


def resolve(
    reference: str | None, entries: list[dict], *, selected: str | None = None
) -> dict | None:
    query = words(reference or "").removeprefix("the ").removeprefix("my ")
    index = ordinal(query)
    if index is not None:
        return entries[index] if index < len(entries) else None
    if query:
        matching = []
        for entry in entries:
            name = words(entry.get("name", ""))
            if (name and (query in name or name in query)) or str(entry.get("id")).lower() == query:
                matching.append(entry)
        if len(matching) == 1:
            return matching[0]
        if len(matching) > 1:
            return None
    if query in {"", "it", "that", "that one", "this one", "this", "cancel it"}:
        previous = [entry for entry in entries if entry.get("id") == selected]
        if len(previous) == 1:
            return previous[0]
        return entries[0] if len(entries) == 1 else None
    return None
