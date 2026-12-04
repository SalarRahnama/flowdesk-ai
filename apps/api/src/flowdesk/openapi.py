import json

from .health import create_app

if __name__ == "__main__":
    print(json.dumps(create_app().openapi(), ensure_ascii=True))
