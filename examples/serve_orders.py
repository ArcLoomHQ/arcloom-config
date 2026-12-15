"""Launch the same synthetic order desk through the JSON and SSE API."""

from arcloom_server.launch import serve
from harness_desk import desk


if __name__ == "__main__":
    serve(desk, title="订单服务台", example="请查询 ORD-1001 的物流状态")
