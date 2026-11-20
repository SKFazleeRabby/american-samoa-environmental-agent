import argparse
from uuid import uuid4


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Test the routed American Samoa Drought Agent in the terminal.",
        epilog="Start the MCP server for analysis and plots. Type exit or quit to leave the chat.",
    )
    parser.add_argument("question", nargs="?", help="Ask a single question and exit. Omit for interactive chat.")
    parser.add_argument("--thread-id", help="Session identifier for the current process.")
    args = parser.parse_args(argv)
    if args.question is not None and not args.question.strip():
        parser.error("Enter a non-empty question.")

    from day14_stream_graph import graph, run_turn

    config = {"configurable": {"thread_id": args.thread_id or f"chat-{uuid4()}"}}
    if args.question is not None:
        run_turn(graph, args.question.strip(), config)
        return 0

    print("American Samoa Drought Agent. Type exit or quit to leave.")
    while True:
        try:
            question = input("\nYou: ").strip()
        except EOFError:
            return 0
        except KeyboardInterrupt:
            print()
            return 130
        if question.casefold() in {"exit", "quit"}:
            return 0
        if question:
            run_turn(graph, question, config)


if __name__ == "__main__":
    raise SystemExit(main())
