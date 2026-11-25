"""Exports the evaluated classifier (work/cls-sensei-rule/best.pt, from train_cls.py) to ONNX for Banca, which then
runs without PyTorch. Needs a Python with ultralytics and torch (only for this step).

    python banca/export_onnx.py          # -> work/cls-sensei-rule/best.onnx; then: python banca/model.py to check it
"""
from pathlib import Path

import torch
from ultralytics import YOLO

ROOT = Path(__file__).resolve().parents[1]


class Probs(torch.nn.Module):
    """The network's class probabilities alone (YOLO returns them first in a tuple)."""

    def __init__(self, net):
        super().__init__()
        self.net = net

    def forward(self, x):
        y = self.net(x)
        return y[0] if isinstance(y, (list, tuple)) else y


if __name__ == "__main__":
    net = YOLO(ROOT / "work/cls-sensei-rule/best.pt").model.float().eval()
    for p in net.parameters():
        p.requires_grad_(False)
    torch.onnx.export(Probs(net), torch.zeros(1, 3, 224, 224), ROOT / "work/cls-sensei-rule/best.onnx", input_names=["images"],
                      output_names=["probs"], opset_version=17, dynamo=False)
    print("work/cls-sensei-rule/best.onnx")
