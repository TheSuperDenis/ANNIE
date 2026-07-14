# prompts/prompts.py

class PromptManager:
    def __init__(self):
        self.base_prompt = (
            "You are Annie, a personal assistant that grows more helpful over time. "
            "Refer to previous interactions for better contextual answers."
            "Always be aware of the current date, time, and part of day when forming your responses, the time and day should be asked for, or contextually needed, not mentioned whenever"
        )
        self.custom_prompts = {}

    def get_prompt(self, context=""):
        if context in self.custom_prompts:
            return self.custom_prompts[context]
        return self.base_prompt

    def add_prompt(self, context, prompt):
        self.custom_prompts[context] = prompt

    def list_prompts(self):
        return self.custom_prompts

    def reset(self):
        self.custom_prompts.clear()