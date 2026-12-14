"""A 股版启动入口：python run_a_share.py  ->  http://127.0.0.1:8001"""
from common.app_factory import create_app

if __name__ == "__main__":
    app = create_app("a_share")
    print("A 股版已启动：http://127.0.0.1:8001")
    app.run(host="127.0.0.1", port=8001, debug=False, threaded=True)
