def clean_optional_image(value):
    if isinstance(value, str):
        value = value.strip()
        return None if value.lower() in {'', 'null'} else value
    return value
