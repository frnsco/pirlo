"""
build_dataset.py
----------------
Fetches reference pools (open tabs) from OpenAlex for 5 landmark papers,
then pairs them with manually-curated citation context sentences.

Output: dataset.json  — list of test cases, each structured as:
{
  "paper": "...",
  "typed_context": "...",    # text the user typed right before the citation
  "true_cited_title": "...", # the paper that should be recommended
  "true_cited_id": "...",    # OpenAlex ID
  "open_tabs": [             # the full reference pool (simulated tab cache)
    {"id": "...", "title": "...", "abstract": "..."},
    ...
  ]
}
"""

import requests, json, time, os

HEADERS = {"User-Agent": "CitationSkipper-feasibility; mailto:research@test.com"}
CACHE_FILE = "openalex_cache.json"

# ── 1. Load / save local cache ──────────────────────────────────────────────
if os.path.exists(CACHE_FILE):
    with open(CACHE_FILE) as f:
        OA_CACHE = json.load(f)
else:
    OA_CACHE = {}

def save_cache():
    with open(CACHE_FILE, "w") as f:
        json.dump(OA_CACHE, f)

# ── 2. OpenAlex helpers ──────────────────────────────────────────────────────
def oa_get(url):
    if url in OA_CACHE:
        return OA_CACHE[url]
    
    for attempt in range(3):
        try:
            time.sleep(0.15)  # polite crawl, well under rate limit
            r = requests.get(url, headers=HEADERS, timeout=15)
            if r.status_code == 200:
                data = r.json()
                OA_CACHE[url] = data
                save_cache()
                return data
            print(f"  [WARN] {r.status_code} for {url}")
            return None
        except requests.exceptions.RequestException as e:
            print(f"  [RETRY {attempt+1}] Connection error fetching {url}: {e}")
            time.sleep(2 ** attempt)
            
    print(f"  [ERROR] Failed to fetch {url} after 3 attempts.")
    return None

def fetch_work(oa_id):
    """Fetch title + abstract + authors + open-access PDF URL for a single OpenAlex work ID."""
    short_id = oa_id.split("/")[-1]
    url = f"https://api.openalex.org/works/{short_id}?select=id,title,abstract_inverted_index,open_access,ids,authorships"
    return oa_get(url)

def extract_author_lastnames(work):
    """Return list of author last names from an OpenAlex work record."""
    authors = []
    for a in (work.get("authorships") or []):
        name = (a.get("author") or {}).get("display_name", "")
        if name:
            authors.append(name.split()[-1])   # last name only
    return authors

def invert_abstract(inv_index):
    """Reconstruct abstract string from OpenAlex inverted index format."""
    if not inv_index:
        return ""
    pos_word = {}
    for word, positions in inv_index.items():
        for p in positions:
            pos_word[p] = word
    return " ".join(pos_word[i] for i in sorted(pos_word))

def get_arxiv_id(work):
    """Extract arXiv ID from OpenAlex ids dict, or from doi field."""
    ids = work.get("ids", {}) or {}
    doi = ids.get("doi", "") or ""
    if "arxiv" in doi.lower():
        # e.g. https://doi.org/10.48550/arxiv.1706.03762
        return doi.split("arxiv.")[-1].strip("/")
    arxiv = ids.get("arxiv", "") or ""
    if arxiv:
        return arxiv.split("/")[-1]
    return None

def fetch_reference_pool(oa_id_or_doi):
    """Fetch a paper's references list, including title, abstract, and open-access PDF URL."""
    url = f"https://api.openalex.org/works/{oa_id_or_doi}?select=id,title,referenced_works"
    data = oa_get(url)
    if not data:
        return []
    ref_ids = data.get("referenced_works", [])
    print(f"  \u2192 {data.get('title')} has {len(ref_ids)} references")

    tabs = []
    for oa_ref_url in ref_ids:
        work = fetch_work(oa_ref_url)
        if not work:
            continue
        title    = work.get("title", "") or ""
        abstract = invert_abstract(work.get("abstract_inverted_index"))
        oa       = work.get("open_access") or {}
        oa_url   = oa.get("oa_url") or ""
        arxiv_id = get_arxiv_id(work)
        # Prefer direct arXiv PDF URL when available
        if arxiv_id and not oa_url:
            oa_url = f"https://arxiv.org/pdf/{arxiv_id}"
        if title:
            tabs.append({
                "id":       work["id"],
                "title":    title,
                "abstract": abstract,
                "authors":  extract_author_lastnames(work),
                "pdf_url":  oa_url,   # populated if open access; used by fetch_full_text.py
            })
    return tabs

# ── 3. Landmark papers + hand-curated citation contexts ──────────────────────
# Format: (paper_name, openalex_id_or_doi, list_of_test_cases)
# Each test case: (typed_context, true_cited_title_keyword)
# The true_cited_title_keyword is matched against the fetched tab titles.
# Use direct OpenAlex IDs (W...) to bypass DOI resolution issues.

PAPERS = [
    # ── Original papers (retained) ────────────────────────────────────────────
    (
        "Attention Is All You Need",
        "doi:10.48550/arXiv.1706.03762",
        [
            (
                "Recurrent neural networks, long short-term memory and gated recurrent neural networks in particular, have been firmly established as state of the art approaches in sequence modeling and transduction problems such as language modeling and machine translation",
                "long short-term memory"
            ),
            (
                "In these models, the number of operations required to relate signals from two arbitrary input or output positions grows in the distance between positions, linearly for ConvS2S and logarithmically for ByteNet",
                "convolutional sequence to sequence"
            ),
            (
                # HARD: describes multi-head attention mechanism without naming paper
                "Instead of performing a single attention function, we found it beneficial to linearly project the queries, keys and values h times with different learned projections to dk, dk and dv dimensions. Multi-head attention allows the model to jointly attend to information from different representation subspaces at different positions",
                "attention"
            ),
            (
                # HARD: positional embeddings without naming paper
                "We also experimented with using learned positional embeddings instead. We found that the two versions produced nearly identical results, so we opted for the sinusoidal version because it may allow the model to extrapolate to sequence lengths longer than those encountered during training",
                "neural machine translation"
            ),
        ]
    ),
    (
        "BERT: Pre-training of Deep Bidirectional Transformers",
        "W2963403868",
        [
            (
                # HARD: describes ELMo's feature-based approach without saying "ELMo"
                "The feature-based approach uses task-specific architectures that include pre-trained representations as additional features. This allows the same pre-trained representations to be used for many tasks without modifying the base architecture",
                "contextualized word"   # → "Deep contextualized word representations"
            ),
            (
                # HARD: describes GPT-style fine-tuning without saying "GPT"
                "The fine-tuning approach introduces minimal task-specific parameters and is trained on downstream tasks by fine-tuning all pre-trained parameters jointly. This approach was previously applied to language models trained in a unidirectional, left-to-right fashion",
                "generative pre-training"  # → "Improving Language Understanding by Generative Pre-Training"
            ),
            (
                "For Question Answering tasks, we use the Stanford Question Answering Dataset which is a reading comprehension dataset consisting of questions posed by crowdworkers on a set of Wikipedia articles",
                "squad"
            ),
        ]
    ),
    (
        "Deep Residual Learning for Image Recognition",
        "doi:10.48550/arXiv.1512.03385",
        [
            (
                "We adopt batch normalization right after each convolution and before activation, following the approach of",
                "batch normalization"
            ),
            (
                # HARD: describes dropout without naming it — only 1 case survived before
                "We do not use dropout in our residual networks. The use of stochastic depth, which randomly drops entire layers during training, was explored in concurrent work as an alternative regularization strategy",
                "dropout"
            ),
            (
                "We evaluate residual networks with a layer of 50, 101, or 152 layers. We adopt bottleneck architectures which is practical for deeper networks, following the design of",
                "very deep convolutional"
            ),
        ]
    ),
    (
        "Adam: A Method for Stochastic Optimization",
        "doi:10.48550/arXiv.1412.6980",
        [
            (
                "Stochastic gradient descent has one learning rate for all parameter updates. AdaGrad is an algorithm for gradient-based optimization that adapts the learning rate to the parameters, performing smaller updates for parameters associated with frequently occurring features and larger updates for parameters associated with infrequent features",
                "adagrad"
            ),
            (
                "We also include comparisons with RMSProp, which normalizes the gradient by an exponentially weighted moving average of squared gradients, which helps deal with non-stationary objectives",
                "rmsprop"
            ),
            (
                # HARD: describes momentum without naming the paper
                "The update incorporates information from past gradients via an exponentially decaying average, which effectively gives the optimizer memory of recent gradient directions and helps accelerate convergence in directions of consistent gradient sign",
                "momentum"
            ),
        ]
    ),
    (
        "Dropout: A Simple Way to Prevent Neural Networks from Overfitting",
        "W2095705004",
        [
            (
                "A fully connected layer occupies most of the parameters, and hence, neurons develop co-adaptations. This is similar to a random forests explanation of why bagging is useful for trees, but not for linear regression",
                "bagging"
            ),
            (
                "Dropout can be seen as a way of regularizing a neural network by adding noise to its hidden units. This is related to work on denoising autoencoders where noise is added to the input units of an autoencoder",
                "denoising"
            ),
            (
                "We applied dropout to the task of classifying objects in natural images using the CIFAR-10 and CIFAR-100 datasets. Data augmentation is also applied to these datasets. The architecture used is a convolutional neural network with max-pooling",
                "maxout"
            ),
        ]
    ),
    (
        "Sequence to Sequence Learning with Neural Networks",
        "doi:10.48550/arXiv.1409.3215",
        [
            (
                "The most related work to ours is the work by Kalchbrenner and Blunsom who were the first to map the input sentence into a vector using a neural network, and then to decode it with another neural network. However, they used a convolutional neural network to encode the input sentence which may make it harder to decode",
                "recurrent continuous translation"
            ),
            (
                "The idea of using a neural network for machine translation is not new. The early work of Forcada and Neco used a simple recurrent neural network for machine translation. More recently, Cho et al. proposed to use an encoder-decoder architecture to map variable-length sequences to fixed-length vectors",
                "learning phrase representations"
            ),
            (
                "Deep neural networks (DNNs) are powerful models that have achieved excellent performance on difficult learning tasks. Although DNNs work well whenever large labeled training sets are available, they cannot be used to map sequences to sequences. In this paper, we present a general end-to-end approach to sequence learning that makes minimal assumptions on the sequence structure. Our method uses a multilayered Long Short-Term Memory to map the input sequence to a vector of a fixed dimensionality",
                "long short-term memory"
            ),
        ]
    ),
    (
        "Playing Atari with Deep Reinforcement Learning",
        "doi:10.48550/arXiv.1312.5602",
        [
            (
                "TD-Gammon and similar online approaches that combine model-free reinforcement learning with neural network function approximators showed strong results in backgammon. Subsequently, serious problems with divergence were reported when combining off-policy learning with non-linear function approximation",
                "reinforcement learning introduction"
            ),
            (
                "Convolutional neural networks have recently shown impressive results on image classification tasks. The key insight is that a convolutional architecture captures local spatial structure naturally. We use a similar architecture here and apply it directly to raw Atari frames",
                "imagenet"
            ),
            (
                "Recent advances in experience replay have shown that storing the agent's data in a replay memory and then uniformly sampling from this memory to update the network at each time step breaks the temporal correlations between sequential observations and thereby stabilizes training",
                "neural fitted"
            ),
        ]
    ),
    (
        "U-Net: Convolutional Networks for Biomedical Image Segmentation",
        "doi:10.48550/arXiv.1505.04597",
        [
            (
                "The architecture consists of a contracting path to capture context and a symmetric expanding path that enables precise localization. Such a fully convolutional network can be trained end-to-end from very few images. The max-pooling operators are replaced by upsampling operators, hence increasing the resolution of the output",
                "fully convolutional"
            ),
            (
                "To allow the network to learn from all available labeled data and still get good generalization, we use excessive data augmentation by applying elastic deformations to the available training images. This allows the network to learn invariance to such deformations without the need to see these transformations in the annotated image corpus",
                "deep neural networks segment"
            ),
            (
                "In many visual recognition tasks, convolutional networks have shown excellent performance. The sliding-window approach was used to win the Electron Microscopy Segmentation Challenge by predicting the class label of each pixel by providing a local region around that pixel as input",
                "sliding window"
            ),
        ]
    ),
    (
        "Very Deep Convolutional Networks (VGGNet)",
        "doi:10.48550/arXiv.1409.1556",
        [
            (
                "Network depth is a critical component for good ImageNet performance. Our contribution is a thorough evaluation of networks of increasing depth using very small 3x3 convolution filters, showing that significant improvement can be achieved by pushing depth to 16-19 weight layers",
                "imagenet"
            ),
            (
                "To cope with overfitting we used dropout regularization for the first two fully-connected layers. The learning rate was decreased by a factor of 10 when the validation set accuracy stopped improving",
                "dropout"
            ),
            (
                "In the test phase the fully-connected layers are first converted to convolutional layers. The resulting fully-convolutional network is then applied to the whole uncropped image and the class score maps are spatially averaged to obtain fixed-size class score vectors",
                "fully convolutional"
            ),
        ]
    ),
    (
        "RoBERTa: A Robustly Optimized BERT Pretraining Approach",
        "doi:10.48550/arXiv.1907.11692",
        [
            (
                "BERT introduced key design choices including masked language modeling and next sentence prediction. We evaluate the impact of these choices and find that BERT was significantly undertrained, and that it can match or exceed the performance of every model published after it",
                "bert"
            ),
            (
                "The byte-pair encoding tokenization algorithm was introduced as a compression algorithm and has since been adapted for neural machine translation and language modeling. It creates a vocabulary by merging frequent character sequences, allowing rare words to be represented as combinations of subwords",
                "byte pair"
            ),
            (
                "We evaluate on the General Language Understanding Evaluation benchmark, which aggregates diverse NLU tasks including textual entailment, sentiment analysis, question answering, and paraphrase detection",
                "glue"
            ),
        ]
    ),
    (
        "Faster R-CNN: Towards Real-Time Object Detection with Region Proposal Networks",
        "doi:10.48550/arXiv.1506.01497",
        [
            (
                "The Region Proposal Network shares full-image convolutional features with the detection network, thus enabling nearly cost-free region proposals. An RPN is a fully convolutional network that simultaneously predicts object bounds and objectness scores at each position",
                "fully convolutional"
            ),
            (
                "Our object detection system is composed of two modules. The first module is a deep fully convolutional network that proposes regions, and the second module is the Fast R-CNN detector that uses the proposed regions",
                "fast r-cnn"
            ),
            (
                "We use ImageNet pre-trained models to initialize the Region Proposal Network and the object detection network. The convolutional layers shared between the two networks are fine-tuned from the ImageNet classification model",
                "imagenet"
            ),
        ]
    ),

    # ── New papers ────────────────────────────────────────────────────────────
    (
        "Densely Connected Convolutional Networks (DenseNet)",
        "doi:10.48550/arXiv.1608.06993",
        [
            (
                # HARD: describes skip connections without saying "residual"
                "Unlike architectures where a layer's output is added to the input of a later layer, we concatenate feature maps from all preceding layers, creating dense connectivity. A key benefit is that gradients can flow directly through identity mappings from the loss to any earlier layer, substantially easing optimization of very deep networks",
                "residual"              # → "Deep Residual Learning for Image Recognition"
            ),
            (
                "We apply batch normalization, followed by ReLU activation and a 3x3 convolution, using this pre-activation ordering throughout the network following",
                "batch normalization"   # → "Batch Normalization: Accelerating Deep Network Training"
            ),
            (
                # HARD: describes dropout without naming it
                "To regularize our fully-connected classification layer, we randomly set activations to zero with probability 0.5 during training, preventing individual neurons from becoming overly specialized to specific training examples",
                "dropout"               # → "Dropout: A Simple Way to Prevent Neural Networks"
            ),
        ]
    ),
    (
        "Language Models are Few-Shot Learners (GPT-3)",
        "doi:10.48550/arXiv.2005.14165",
        [
            (
                # HARD: describes the transformer architecture without naming the paper
                "We use the same transformer architecture that applies alternating layers of multi-head self-attention and position-wise feedforward networks, with layer normalization applied prior to each sub-layer rather than after",
                "attention"             # → "Attention Is All You Need"
            ),
            (
                # HARD: describes BERT-style pretraining without saying BERT
                "An alternative to the few-shot approach is to pretrain the model using a masked prediction objective on a large corpus and then fine-tune with supervised labels on each downstream task. This approach has achieved strong results but requires a separate fine-tuned model per task",
                "bert"                  # → "BERT: Pre-training of Deep Bidirectional Transformers"
            ),
            (
                "We find that larger models make increasingly efficient use of in-context information. Scaling laws predict that model performance improves as a power law with the amount of compute, the number of parameters, and the size of the training dataset",
                "scaling laws"          # → "Scaling Laws for Neural Language Models"
            ),
        ]
    ),
    (
        "An Image is Worth 16x16 Words: Transformers for Image Recognition at Scale (ViT)",
        "doi:10.48550/arXiv.2010.11929",
        [
            (
                # HARD: describes self-attention applied to images without naming the paper
                "We split each image into a grid of fixed-size non-overlapping patches, project each patch to a latent vector, prepend a learnable classification token to the sequence, and feed the resulting sequence to a standard encoder. The model attends jointly over all patch positions",
                "attention"             # → "Attention Is All You Need"
            ),
            (
                # HARD: describes ResNet comparison without saying "residual"
                "When not pre-trained on large datasets, our model performs worse than convolutional baselines of comparable size. We compare against the standard deep convolutional architecture, which uses shortcut connections between layers to enable training of networks with over 100 layers",
                "residual"              # → "Deep Residual Learning for Image Recognition"
            ),
            (
                "We evaluate on the standard image classification benchmark. The model pre-trained on JFT-300M achieves state-of-the-art results, slightly above the best reported numbers on this dataset",
                "imagenet"              # → ImageNet paper
            ),
        ]
    ),
    (
        "EfficientNet: Rethinking Model Scaling for Convolutional Neural Networks",
        "doi:10.48550/arXiv.1905.11946",
        [
            (
                "Our model achieves 84.3% top-1 accuracy on ImageNet while being 8.4x smaller and 6.1x faster on inference than the best existing convolutional network",
                "imagenet"              # → ImageNet paper (easy)
            ),
            (
                # HARD: describes depthwise separable convolutions without naming MobileNet
                "The core building block of our network uses a factorized convolution design where a depthwise convolution applies a single filter per input channel, followed by a 1×1 convolution to project across channels. This factorization substantially reduces parameter count and inference cost",
                "mobilenet"             # → "MobileNets: Efficient CNNs for Mobile Vision Applications"
            ),
            (
                # HARD: describes NAS without naming it
                "Our baseline network was obtained by performing a multi-objective neural architecture search that optimizes for both accuracy and floating-point operations, using a factorized hierarchical search space and rewarding architectures that achieve good accuracy with fewer FLOPS",
                "neural architecture search"  # → NAS paper
            ),
        ]
    ),
    (
        "Proximal Policy Optimization Algorithms (PPO)",
        "doi:10.48550/arXiv.1707.06347",
        [
            (
                # HARD: describes TRPO constraint without naming it
                "We want to improve the policy at each step while ensuring the update does not move too far from the current policy. Prior work enforced this by solving a constrained optimization problem using conjugate gradient and a line search, but this approach is complicated to implement and computationally expensive",
                "trust region"          # → "Trust Region Policy Optimization"
            ),
            (
                # HARD: describes A3C without naming it
                "Asynchronous methods run multiple agents in parallel with separate environment instances, sharing gradient updates to a central parameter server. This approach decorrelates training data and enables effective use of multi-core CPUs without a replay buffer",
                "asynchronous"          # → "Asynchronous Methods for Deep Reinforcement Learning"
            ),
            (
                "We test our algorithm on a suite of continuous control tasks. The agent observes the state of the environment and learns a Gaussian policy over joint torques to maximize cumulative reward",
                "continuous control"    # → some MuJoCo/continuous control paper
            ),
        ]
    ),
    (
        "Mask R-CNN",
        "doi:10.48550/arXiv.1703.06870",
        [
            (
                # HARD: describes FPN without naming it
                "To detect objects at multiple scales, we use a feature hierarchy built on top of a backbone network. Features from different levels of the hierarchy are combined by a top-down pathway with lateral connections, producing a multi-scale feature pyramid from a single-scale input",
                "feature pyramid"       # → "Feature Pyramid Networks for Object Detection"
            ),
            (
                "We extend Faster R-CNN by adding a branch for predicting segmentation masks on each Region of Interest in parallel with the existing branch for classification and bounding-box regression",
                "faster r-cnn"          # → "Faster R-CNN" (easy)
            ),
            (
                # HARD: describes RoIAlign vs RoIPool without naming either
                "Standard region-of-interest pooling operations use quantization of the floating-number RoI into the discrete granularity of the feature map, introducing misalignments between the RoI and the extracted features. We eliminate this quantization by computing exact values at each sampling point using bilinear interpolation",
                "spatial pyramid"       # → "Spatial Pyramid Pooling" paper
            ),
        ]
    ),
]

# ── 4. Build dataset ──────────────────────────────────────────────────────────
def find_tab(tabs, keyword):
    """Find a tab whose title contains the keyword (case-insensitive)."""
    kw = keyword.lower()
    matches = [t for t in tabs if kw in t["title"].lower()]
    return matches[0] if matches else None

def main():
    dataset = []

    for paper_name, doi_path, test_cases in PAPERS:
        print(f"\nFetching references for: {paper_name}")
        tabs = fetch_reference_pool(doi_path)
        print(f"  Fetched {len(tabs)} reference tabs, {sum(1 for t in tabs if t['abstract'])} with abstracts")

        for typed_ctx, cite_keyword in test_cases:
            true_tab = find_tab(tabs, cite_keyword)
            if not true_tab:
                print(f"  [SKIP] Could not find tab matching '{cite_keyword}' in reference pool")
                continue
            dataset.append({
                "paper": paper_name,
                "typed_context": typed_ctx,
                "true_cited_title": true_tab["title"],
                "true_cited_id": true_tab["id"],
                "open_tabs": tabs
            })
            print(f"  [OK] Context -> '{true_tab['title'][:60]}...'")

    print(f"\n✓ Built {len(dataset)} test cases from {len(PAPERS)} papers.")
    with open("dataset.json", "w") as f:
        json.dump(dataset, f, indent=2)
    print("Saved to dataset.json")

if __name__ == "__main__":
    main()
