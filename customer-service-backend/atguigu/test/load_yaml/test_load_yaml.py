from pathlib import Path
import yaml

path = r"C:\Users\Administrator\Desktop\智能客服\ecommerce-customer-service\customer-service-backend\atguigu\test\load_yaml\user_flows.yml"

flow_path = Path(path)
with flow_path.open("r", encoding="utf-8") as f:
    data = yaml.safe_load(f) or {}

    print(data)
