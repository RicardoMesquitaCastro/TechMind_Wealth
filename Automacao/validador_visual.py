"""CLIP local: similaridade, nao probabilidade de seguranca."""
import torch
from transformers import CLIPModel, CLIPProcessor

class ValidadorVisual:
    def __init__(self, config):
        self.config = config
        self.device = 'cuda' if torch.cuda.is_available() else 'cpu'
        self.processor = CLIPProcessor.from_pretrained(config['modelo'])
        self.model = CLIPModel.from_pretrained(config['modelo']).to(self.device).eval()
        print('CLIP carregado:', self.device)

    def avaliar(self, image, query, essenciais=()):
        positivos = [query, *essenciais]
        negativos = self.config['negativos']
        texts = positivos + negativos
        inputs = self.processor(text=texts, images=image.convert('RGB'), return_tensors='pt', padding=True, truncation=True).to(self.device)
        with torch.inference_mode():
            out = self.model(**inputs)
            scores = (out.logits_per_image[0] / self.model.logit_scale.exp()).float().cpu().tolist()
        principal = scores[0]
        core = min(scores[:len(positivos)])
        negative = max(scores[len(positivos):])
        ok = principal >= self.config['similaridade_minima'] and core >= self.config['similaridade_essencial'] and principal-negative >= self.config['margem_negativa']
        return dict(aprovada=ok, similaridade=principal, essencial=core, negativo_maximo=negative, pontuacoes=dict(zip(texts,scores)), revisao_humana_necessaria=True)
