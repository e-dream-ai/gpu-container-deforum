FROM scratch AS deforum-source
ARG DEFORUM_REF=main
ADD https://github.com/e-dream-ai/deforum-studio.git#${DEFORUM_REF} /

FROM busybox:1.37 AS deforum
COPY --from=deforum-source / /deforum
RUN test -f /deforum/src/ComfyUI/main.py && \
    rm -rf /deforum/.git /deforum/src/ComfyUI/.git

FROM nvidia/cuda:12.4.1-cudnn-devel-ubuntu22.04

ADD --link --checksum=sha256:440a7f226b3afad84bd5b716635a631fe25c99dea71760e0a8be56d1e7a2f447 \
    https://civitai.com/api/download/models/265938?fileId=207131 \
    /deforum_storage/models/protovisionXLHighFidelity3D_releaseV660Bakedvae.safetensors

ADD --link --checksum=sha256:2f21e586477d90cb9624c7eef5df7891edca49a1c4795ee2cb631fd4daa6ca69 \
    https://github.com/intel-isl/DPT/releases/download/1_0/dpt_large-midas-2f21e586.pt \
    /deforum_storage/models/other/dpt_large-midas-2f21e586.pt

ADD --link --checksum=sha256:3c917d1b86d058918d4055e70b2cdb9696ec4967bb2d8f05c0051263c1ac9641 \
    https://github.com/hithereai/deforum-for-automatic1111-webui/releases/download/AdaBins/AdaBins_nyu.pt \
    /deforum_storage/models/other/AdaBins_nyu.pt

ADD --link --checksum=sha256:9e82fae840d76e8d3d64d363b3dca7678a597e1d086b9affdb78eb3f38a3da16 \
    https://github.com/rwightman/pytorch-image-models/releases/download/v0.1-weights/tf_efficientnet_b5_ap-9e82fae8.pth \
    /deforum_storage/torch/hub/checkpoints/tf_efficientnet_b5_ap-9e82fae8.pth

ADD --link https://github.com/rwightman/gen-efficientnet-pytorch.git#771ce082b2ce6d033f55b3d47c1f77389ad3c180 \
    /deforum_storage/torch/hub/rwightman_gen-efficientnet-pytorch_master

ADD --link --checksum=sha256:f0c8314674a6ba97787584fb04d59df9c6051ad5b735c89704f60801eece34d1 \
    https://github.com/dajes/frame-interpolation-pytorch/releases/download/v1.0.0/film_net_fp16.pt \
    /deforum_storage/models/other/film_net_fp16.pt

ADD --link --checksum=sha256:e55fd00f3cc184e3c65961f4bb827a9da022e78eed36b055242c0ac30000d533 \
    https://github.com/Fannovel16/ComfyUI-Frame-Interpolation/releases/download/models/rife49.pth \
    /deforum_storage/models/other/vfi_rife/rife49.pth

ADD --link --checksum=sha256:ff5fadd56d26b40647388883af1547351ea17868b765c05b27231e72dd16a322 \
    https://download.pytorch.org/models/raft_large_C_T_SKHT_V2-ff5fadd5.pth \
    /deforum_storage/torch/hub/checkpoints/raft_large_C_T_SKHT_V2-ff5fadd5.pth

ADD --link --checksum=sha256:f11bdf7ec6fc4091fd7e3d6aab6f5c0e07df70fa52ebff467ff4ebd3454a3d8e \
    https://civitai.com/api/download/models/303921?fileId=239909 \
    /deforum_storage/models/loras/ral-frctlgmtry.safetensors

ADD --link --checksum=sha256:6273c73a031eeee9d0e1d8332d7edfa6794911fd97f72de72fe8a626cd8518b3 \
    https://civitai.com/api/download/models/1019727?fileId=925344 \
    /deforum_storage/models/loras/kaleidoscope-style.safetensors

ADD --link --checksum=sha256:2739b14644afbbb565d6ac258eefc932c670f5fb21e3c39d22aecb6059b77545 \
    https://civitai.com/api/download/models/595769?fileId=510927 \
    /deforum_storage/models/loras/holographic-style.safetensors

ADD --link --checksum=sha256:afd615c10b75b5d3dfd8a3ed4156ce8e131d10fd9be4b6408710183901996e03 \
    https://civitai.com/api/download/models/233612?fileId=180294 \
    /deforum_storage/models/loras/chrome-style.safetensors

ADD --link --checksum=sha256:b768a9b0fb34ce757689d1b196e7701cf47e072a1dfd6583f277f6251471e6e7 \
    https://civitai.com/api/download/models/255200?fileId=197928 \
    /deforum_storage/models/loras/bismuth-style.safetensors

ADD --link --checksum=sha256:12c6b942f0d9a705836664f917c844c64bc2c77da8d264f4e3c5d30443a8ec95 \
    https://civitai.com/api/download/models/284883?fileId=223426 \
    /deforum_storage/models/loras/color-swirl-style.safetensors

ADD --link --checksum=sha256:eaf8e1e2968ae700a969734834b60e5549f294f93cfe2eed494b38836aeb2de7 \
    https://civitai.com/api/download/models/275323?fileId=215244 \
    /deforum_storage/models/loras/trichom-style.safetensors

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    ROOT_PATH=/deforum_storage \
    TORCH_HOME=/deforum_storage/torch \
    COMFY_AUTO_INSTALL=false

RUN apt-get update && \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends git python3-pip && \
    rm -rf /var/lib/apt/lists/*

COPY --link requirements/ /opt/requirements/
COPY --link --from=deforum /deforum/setup.py /opt/deforum-deps/setup.py
RUN mkdir /opt/deforum-deps/src && \
    touch /opt/deforum-deps/README.md && \
    pip install -c /opt/requirements/constraints.txt \
      "/opt/deforum-deps[comfy_nodes]" runpod boto3 requests && \
    pip uninstall -y opencv-python opencv-python-headless && \
    pip install --no-deps --force-reinstall -r /opt/requirements/overrides.txt && \
    rm -rf /opt/deforum-deps

COPY --link --from=deforum /deforum /workdir/deforum

WORKDIR /workdir/deforum

RUN pip install --no-deps -e . && \
    python3 src/deforum/generators/comfy_nodes.py --comfy-path src/ComfyUI --required-only && \
    python3 -m compileall -q src

COPY --link src/ src/

ENTRYPOINT ["python3", "src/handler.py"]
