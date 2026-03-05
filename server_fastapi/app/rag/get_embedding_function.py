from langchain_ollama import OllamaEmbeddings
from langchain_community.embeddings import HuggingFaceEmbeddings
from langchain_community.embeddings.jina import JinaEmbeddings
from langchain_community.embeddings.sentence_transformer import SentenceTransformerEmbeddings
from typing import Literal
from langchain_community.embeddings.bedrock import BedrockEmbeddings

def get_embedding_function(
    backend: Literal["ollama", "huggingface", "sentence", "jina"] = "ollama",
    model_name: str = None,
):
    """
    Returns an embedding function based on selected backend.

    Parameters
    ----------
    backend : str
        One of ["ollama", "huggingface", "sentence", "jina"]
    model_name : str, optional
        Custom model name, otherwise defaults to a strong free model.

    Returns
    -------
    embeddings : Embeddings
        LangChain-compatible embedding model.
    """

    # ✅ 1. Ollama Embeddings (local, free)
    if backend == "ollama":
        model = model_name or "llama3"
        print(f"Using Ollama embeddings with model: {model}")
        return OllamaEmbeddings(model=model)

    # ✅ 2. Hugging Face Transformer models (local, free)
    elif backend == "huggingface":
        model = model_name or "sentence-transformers/all-MiniLM-L6-v2"
        print(f"Using Hugging Face embeddings: {model}")
        return HuggingFaceEmbeddings(model_name=model)

    # ✅ 3. SentenceTransformer (direct, local, free)
    elif backend == "sentence":
        model = model_name or "all-mpnet-base-v2"
        print(f"Using SentenceTransformer embeddings: {model}")
        return SentenceTransformerEmbeddings(model_name=model)

    # ✅ 4. Jina Embeddings (free, good for long texts)
    elif backend == "jina":
        model = model_name or "jina-embeddings-v2-base-en"
        print(f"Using Jina embeddings: {model}")
        return JinaEmbeddings(model_name=model)

    else:
        raise ValueError(f"Unknown backend '{backend}'. Choose from ollama, huggingface, sentence, jina.")

#def get_embedding_function():
#    #embeddings = BedrockEmbeddings(
#    #    credentials_profile_name="default", region_name="us-east-1"
#    #)
#    embeddings = OllamaEmbeddings(model="llama3")
#    return embeddings


# Example: get_embedding_function() with multiple free embedding sources

#def get_embedding_function(model_name: str = "ollama_nomic"):
#    """
#    Returns an embedding model based on the chosen backend.
#    Supported free backends:
#      - 'ollama_llama3'         : Ollama Llama3 (not ideal, general LLM)
#      - 'ollama_nomic'          : Ollama Nomic Embed Text
#      - 'ollama_mxbai'          : Ollama MXBAI Embed Large
#      - 'ollama_snowflake'      : Ollama Snowflake Arctic Embed
#      - 'huggingface_minilm'    : Sentence Transformers all-MiniLM-L6-v2
#      - 'huggingface_mpnet'     : Sentence Transformers all-mpnet-base-v2
#      - 'huggingface_bge'       : BGE-base-en
#      - 'huggingface_e5'        : E5-base-v2
#      - 'huggingface_jina'      : Jina Embeddings v2 (long-context)
#    """
#
#    # === Option 1: Ollama Embeddings (local, free) ===
#    if model_name == "ollama_llama3":
#        from langchain_ollama import OllamaEmbeddings
#        return OllamaEmbeddings(model="llama3")
#
#    elif model_name == "ollama_nomic":
#        from langchain_ollama import OllamaEmbeddings
#        return OllamaEmbeddings(model="nomic-embed-text")
#
#    elif model_name == "ollama_mxbai":
#        from langchain_ollama import OllamaEmbeddings
#        return OllamaEmbeddings(model="mxbai-embed-large")
#
#    elif model_name == "ollama_snowflake":
#        from langchain_ollama import OllamaEmbeddings
#        return OllamaEmbeddings(model="snowflake-arctic-embed")
#
#    # === Option 2: Hugging Face / Sentence Transformers (free, offline) ===
#    elif model_name == "huggingface_minilm":
#        from langchain_community.embeddings import HuggingFaceEmbeddings
#        return HuggingFaceEmbeddings(model_name="sentence-transformers/all-MiniLM-L6-v2")
#
#    elif model_name == "huggingface_mpnet":
#        from langchain_community.embeddings import HuggingFaceEmbeddings
#        return HuggingFaceEmbeddings(model_name="sentence-transformers/all-mpnet-base-v2")
#
#    elif model_name == "huggingface_bge":
#        from langchain_community.embeddings import HuggingFaceEmbeddings
#        return HuggingFaceEmbeddings(model_name="BAAI/bge-base-en")
#
#    elif model_name == "huggingface_e5":
#        from langchain_community.embeddings import HuggingFaceEmbeddings
#        return HuggingFaceEmbeddings(model_name="intfloat/e5-base-v2")
#
#    elif model_name == "huggingface_jina":
#        from langchain_community.embeddings import HuggingFaceEmbeddings
#        return HuggingFaceEmbeddings(model_name="jinaai/jina-embeddings-v2-base-en")
#
#    else:
#        raise ValueError(f"Unknown embedding model: {model_name}")
