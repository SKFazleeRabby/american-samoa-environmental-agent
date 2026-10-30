from ai_drought_agent.app.agents.routers.router_agent import RouterAgent

router = RouterAgent()

questions = ["What is SPI?", "How much rainfall did NSTU receive over the last 30 days?", "When was the last severe drought in American Samoa?", "Plot NSTU rainfall for the last 90 days."]

for question in questions:
    result = router.route(question)
    print(question)
    print(result.model_dump())
    print()