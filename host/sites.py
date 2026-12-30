"""What yt-dlp knows about a page, without any network request."""

# yt-dlp has entries for sites it refuses to download from, for example because of DRM
REFUSED = ("DRM", "Piracy", "Liability")


def probe(url):
    from yt_dlp.extractor import gen_extractor_classes  # takes most of a second, so only when needed
    for extractor in gen_extractor_classes():
        name = extractor.IE_NAME
        if name == "generic" or not extractor.suitable(url):
            continue
        if name in REFUSED:
            return {"extractor": None, "kind": "refused"}
        # yt-dlp does not classify the YouTube feeds, such as the home page
        is_list = extractor._RETURN_TYPE == "playlist" or (extractor._RETURN_TYPE is None and name.startswith("youtube:"))
        return {"extractor": name, "kind": "list" if is_list else "video"}
    return {"extractor": None, "kind": "unknown"}
