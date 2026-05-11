# 1. 从配置中心读取的动态规则 (字符串)
expression = "slots.get('order_number', '').strip() and len(slots.get('order_number', '').strip()) >= 5"

# 2. 系统当前收集到的用户上下文 (字典)
document = {'context': {}, 'flow_id': 'refund_request', 'slots': {'order_number': 'unknown'}, 'step_id': 'ask_order_number'}
safe_builtins = {
    "len": len,
    # 如果将来需要用到类型转换，也可以在这里加: "int": int, "str": str, "bool": bool
}
# 3. 执行您提供的那行代码
# eval 会在安全的沙箱中计算: 65 >= 60 and True == True
result = bool(eval(expression, {"__builtins__": safe_builtins}, document))
print(result) # 输出: True