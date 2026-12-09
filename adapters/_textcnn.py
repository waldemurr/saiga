"""TextCNN student architecture (candidate F).

Own module so `import torch` here never leaks into other candidates' eval
children: only f_distill imports this (lazily, inside its methods).
"""

import torch
import torch.nn as nn


class TextCNN(nn.Module):
    """Word-id CNN sentence classifier (ceiling ~3M params at 30k vocab;\n    vocab-bounded in practice -- the fitted size prints at fit time)."""

    def __init__(self, vocab_size: int, dim=96, channels=128, kernels=(3, 4, 5),
                 dropout=0.2):
        super().__init__()
        self.embed = nn.Embedding(vocab_size, dim, padding_idx=0)
        self.convs = nn.ModuleList([nn.Conv1d(dim, channels, k) for k in kernels])
        self.dropout = nn.Dropout(dropout)
        self.fc = nn.Linear(channels * len(kernels), 1)

    def forward(self, ids):  # ids: (B, T) long
        x = self.embed(ids).transpose(1, 2)  # (B, dim, T)
        pooled = [torch.relu(conv(x)).max(dim=2).values for conv in self.convs]
        return self.fc(self.dropout(torch.cat(pooled, dim=1))).squeeze(1)
