"""美股版启动入口：python run_us_stock.py  ->  http://127.0.0.1:8002"""
from common.app_factory import create_app

if __name__ == "__main__":
    app = create_app("us_stock")
    print("美股版已启动：http://127.0.0.1:8002")
    app.run(host="127.0.0.1", port=8002, debug=False, threaded=True)
