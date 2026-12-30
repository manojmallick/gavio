# LlamaIndex instrumentation

This offline example attaches Gavio's metadata-only event handler to the
LlamaIndex instrumentation dispatcher. It records LLM lifecycle, model name,
span, elapsed time, token usage when supplied, and tool names. Prompt text,
responses, and tool arguments are excluded from records.

The handler observes events. It does not govern model dispatch. For policy
enforcement, the LlamaIndex model implementation must call a configured Gavio
Gateway.

Install the optional framework package and run the sample from the repository
root.

```bash
python -m pip install -e 'packages/gavio-py[llamaindex]'
PYTHONPATH=packages/gavio-py python examples/integrations/llamaindex/recipe.py
```

The compatibility gate currently tests `llama-index-core==0.14.26`.
