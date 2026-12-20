# AI tools used

The submission writeup must list every AI tool the team used. Keep this file up to date: when you start using a new tool, model, skill or MCP server, add it here in the same commit.

| Tool | Made by | What we used it for |
|---|---|---|
| Claude Code | Anthropic | Writing, testing and reviewing code in this repo |
| Claude (chat) | Anthropic | Research, planning and the written plan |
| ChatGPT | OpenAI | Planning and review |
| frontend-design skill ([anthropics/skills](https://github.com/anthropics/skills)) | Anthropic | Design guidance for the dashboard in Claude Code |
| Playwright MCP | Microsoft | Letting Claude Code open and check the dashboard in a browser |
| AWS MCP Server (via `mcp-proxy-for-aws`) | AWS | Letting Claude Code read AWS docs and our account during setup |
| Whisper (tiny) by OpenAI, fine-tuned for Hindi by ARTPARK-IISc: [`ARTPARK-IISc/whisper-tiny-vaani-hindi`](https://huggingface.co/ARTPARK-IISc/whisper-tiny-vaani-hindi) (Apache-2.0), ONNX conversion [`astronova001/whisper-tiny-hindi-ONNX`](https://huggingface.co/astronova001/whisper-tiny-hindi-ONNX) | OpenAI; ARTPARK-IISc (fine-tune); astronova001 (ONNX conversion) | Part of the product: the Speak button turns a Hindi voice note into text inside the user's browser. Pretrained weights, used as is, not trained by us. The first use downloads about 120 MB from Hugging Face; the audio never leaves the device |
| transformers.js (`@huggingface/transformers` 4.3.2, Apache-2.0) | Hugging Face | Part of the product: runs the Whisper model in the browser (WebAssembly), loaded from jsDelivr with its ONNX Runtime Web |

Amazon Transcribe is part of the product itself, not a tool we used to build it. Amazon Bedrock is an optional, off-by-default switch in the product and was not used in the demo. Both are described in the README.
