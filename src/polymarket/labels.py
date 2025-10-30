def extract_labels(event_json):
    tags=event_json['tags']
    tags_label=[tag['label'] for tag in tags]
    return tags_label