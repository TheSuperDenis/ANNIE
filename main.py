import os
from dotenv import load_dotenv

load_dotenv()

from api.ollama import query_ollama
from memory.session import SessionMemory
from prompts.prompts import PromptManager

APP_THEME = "darkly"


if __name__ == "__main__":
    print("Annie is ready. Type 'exit' to quit.")
    memory = SessionMemory()
    prompt_manager = PromptManager()

    while True:
        user_input = input("You: ")
        if user_input.lower() == "exit":
            break

        # Example trigger: if input is a file path or special keyword like "upload image"
        if user_input.lower().startswith("upload "):
            image_path = user_input[7:].strip()
            if os.path.exists(image_path):
                from vision.blip2 import analyze_image  # or whatever module you're using
                image_output = analyze_image(image_path)
                print("BLIP-2 Vision Output:", image_output)
                memory.add_message("assistant", f"BLIP-2 Vision Output: {image_output}")
            else:
                print("File not found.")
            continue

        memory.add_message("user", user_input)
        conversation = memory.get_history()

        # Keep image context (e.g. BLIP-2 caption) in memory
        image_context = ""
        for msg in conversation:
            if msg['role'] == 'assistant' and msg['content'].startswith("BLIP-2 Vision Output:"):
                image_context = msg['content']
                break

        # Build the prompt with vision context if present
        prompt_context = "\n".join([f"{msg['role']}: {msg['content']}" for msg in conversation[-10:]])
        system_prompt = prompt_manager.get_prompt()
        full_prompt = f"{system_prompt}\n\n{image_context}\n\n{prompt_context}\nassistant:"

        response = query_ollama(full_prompt)
        
        
        print("Annie:", response)

        memory.add_message("assistant", response)
