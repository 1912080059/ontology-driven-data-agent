import sys

from core.agent_loop import AgentLoop


def main():
    # 单个 Agent 实例贯穿整个会话，多轮对话上下文持久保留
    agent = AgentLoop()

    print("=== 本体知识图谱智能查询 Agent ===")
    print("支持多轮对话，按 Ctrl+Z 退出\n")

    while True:
        try:
            question = input("您：").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n已退出。")
            sys.exit(0)

        if not question:
            continue
        if question.lower() in ("exit", "quit"):
            print("已退出。")
            sys.exit(0)

        answer = agent.run(question)
        print(f"\nAgent：{answer}\n")


if __name__ == "__main__":
    main()

