"""Testes offline para a proposta HA-004."""
import io
import json
import sys
import tempfile
import subprocess
import time
import unittest
from datetime import datetime, timezone
from email.message import Message
from email.utils import format_datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

from PIL import Image
from automatico_visual import _coletar
from compatibilidade_visual import CompatibilidadeVisual, triagem_metadados
from configuracao import carregar_configuracao
from persistencia_visual import ProgressoVisual, bloqueio, gravar_json, ler_json, rejeicao
from pixabay_visual import buscar
from plano_visual import plano
from rede_visual import OrcamentoEsgotado, PausaProvedor, RedeVisual, espera_retry_after, politica_coleta


class Relogio:
    def __init__(self, inicio=0):
        self.tempo = inicio
        self.esperas = []

    def agora(self):
        return self.tempo

    def dormir(self, segundos):
        self.esperas.append(segundos)
        self.tempo += segundos


def erro_http(codigo, retry=None):
    cabecalhos = Message()
    if retry is not None:
        cabecalhos["Retry-After"] = retry
    return HTTPError("https://example.invalid/?key=segredo-sintetico", codigo, "simulado", cabecalhos, None)


class TestesOffline(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.pasta = Path(temp.name)
        self.config = carregar_configuracao("despertar_palavra")
        self.regra = politica_coleta(self.config, "pixabay")
        self.clock = Relogio()
        self.rede = RedeVisual(self.pasta, "pixabay", self.regra, self.clock.agora, self.clock.dormir)

    def test_retry_segundos_data_e_invalido(self):
        agora = 10000
        self.assertEqual(espera_retry_after("7200", agora, 3600), 7200)
        self.assertEqual(espera_retry_after("10", agora, 3600), 3600)
        data = format_datetime(datetime.fromtimestamp(agora + 5400, timezone.utc), usegmt=True)
        self.assertEqual(espera_retry_after(data, agora, 3600), 5400)
        for valor in (None, "", "amanha"):
            self.assertEqual(espera_retry_after(valor, agora, 3600), 3600)

    def test_limite_429_pausa_persistida(self):
        def falhar():
            raise erro_http(429, "3700")

        with self.assertRaises(PausaProvedor) as capturado:
            self.rede.executar("pesquisa", falhar)
        self.assertEqual(self.clock.esperas, [3700, 3700])
        self.assertEqual(capturado.exception.liberar_em, 11100)
        self.assertEqual(ler_json(self.pasta / "pixabay.json", {})["requisicoes"]["pesquisa"], 3)
        segundo = RedeVisual(self.pasta, "pixabay", self.regra, self.clock.agora, self.clock.dormir)
        self.assertEqual(segundo.executar("download", self.clock.agora), 11100)
        self.assertEqual(self.clock.esperas, [3700, 3700, 3700])

    def test_intervalo_entre_instancias_e_401_403(self):
        self.assertEqual(self.rede.executar("download", self.clock.agora), 0)
        for codigo, esperado in ((401, 5), (403, 10)):
            def falhar():
                self.assertEqual(self.clock.agora(), esperado)
                raise erro_http(codigo)
            outro = RedeVisual(self.pasta, "pixabay", self.regra, self.clock.agora, self.clock.dormir)
            with self.assertRaisesRegex(RuntimeError, f"^HTTP {codigo} em download$"):
                outro.executar("download", falhar)
        estado = ler_json(self.pasta / "pixabay.json", {})
        self.assertNotIn("liberar_em", estado)
        self.assertEqual(estado["requisicoes"]["download"], 3)

    def test_orcamento_conta_repeticao_e_desativar_retomada(self):
        reservas = []
        def reservar():
            if reservas:
                raise OrcamentoEsgotado()
            reservas.append(True)
        def falhar():
            raise erro_http(429)
        with self.assertRaises(OrcamentoEsgotado):
            self.rede.executar("download", falhar, reservar)
        self.assertEqual(ler_json(self.rede.estado, {})["liberar_em"], 3600)
        self.assertEqual(ler_json(self.rede.estado, {})["requisicoes"]["download"], 1)
        politica = {**self.regra, "retomada_automatica": False}
        nova = RedeVisual(self.pasta / "sem_retomada", "pixabay", politica, self.clock.agora, self.clock.dormir)
        with self.assertRaises(PausaProvedor):
            nova.executar("pesquisa", falhar)

    def test_cache_sem_requisicao(self):
        chamadas = []
        def abrir(req, timeout):
            chamadas.append(timeout)
            return io.BytesIO(b'{"hits":[]}')
        self.clock.tempo = time.time()
        cache = self.pasta / "cache"
        self.assertEqual(buscar("chave-sintetica", "natureza", 20, cache, abrir, rede=self.rede), {"hits": []})
        self.assertEqual(buscar("chave-sintetica", "natureza", 20, cache, abrir, rede=self.rede), {"hits": []})
        self.assertEqual(chamadas, [30])
        self.assertEqual(ler_json(self.rede.estado, {})["requisicoes"], {"pesquisa": 1})

    def test_concorrencia_e_liberacao_em_outro_processo(self):
        codigo = """
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from persistencia_visual import bloqueio, BloqueioOcupado
try:
    with bloqueio(Path(sys.argv[2])):
        print('adquirido')
except BloqueioOcupado:
    print('ocupado')
"""
        trava = self.pasta / "projeto.lock"
        args = [sys.executable, "-I", "-B", "-c", codigo, str(Path(__file__).resolve().parent), str(trava)]
        with bloqueio(trava):
            self.assertEqual(subprocess.check_output(args).strip(), b"ocupado")
        self.assertEqual(subprocess.check_output(args).strip(), b"adquirido")

    def test_arquivo_ausente_corrompido_orfao_e_sem_sobrescrita(self):
        obj = ProgressoVisual(self.pasta, {"Cena_01", "Cena_02", "Cena_03"})
        for id_, pasta in enumerate(("Cena_01", "Cena_02"), 1):
            obj.salvar(pasta, Image.new("RGB", (20, 40)), {"id": id_, "largura": 20, "altura": 40, "sha256": "original"})
        first = self.pasta / obj.validos["Cena_01"]["arquivo"]
        first.unlink()
        second = self.pasta / obj.validos["Cena_02"]["arquivo"]
        second.write_bytes(b"danificado")
        dir_ = self.pasta / "Cena_03"
        dir_.mkdir()
        orphan = dir_ / "pixabay_3.jpg"
        orphan.write_bytes(b"orfao")
        novo = ProgressoVisual(self.pasta, obj.esperadas)
        avisos = novo.reconciliar()
        self.assertEqual(len(avisos), 3)
        self.assertEqual(novo.validos, {})
        novo.salvar("Cena_03", Image.new("RGB", (20, 40)), {"id": 3, "largura": 20, "altura": 40})
        self.assertEqual(orphan.read_bytes(), b"orfao")
        self.assertTrue(novo.validos["Cena_03"]["arquivo"].endswith("pixabay_3_2.jpg"))
        novo.salvar("Cena_01", Image.new("RGB", (20, 40)), {"id": 1, "largura": 20, "altura": 40})
        self.assertIn("Cena_01", novo.validos)

    def test_retomar_interrupcao_entre_link_e_catalogo(self):
        progresso = ProgressoVisual(self.pasta, {"Cena_01"})
        with patch.object(progresso, "_confirmar", side_effect=OSError("interrupcao simulada")):
            with self.assertRaises(OSError):
                progresso.salvar("Cena_01", Image.new("RGB", (20, 40)), {
                    "id": 1, "largura": 20, "altura": 40, "sha256_original": "bytes recebidos"
                })
        novo = ProgressoVisual(self.pasta, {"Cena_01"})
        self.assertTrue(novo.diario.exists())
        novo.reconciliar()
        self.assertEqual(novo.validos["Cena_01"]["sha256_original"], "bytes recebidos")
        self.assertIn("sha256_jpeg", novo.validos["Cena_01"])
        self.assertFalse(novo.diario.exists())

    def test_rejeicao_variante_e_criterio(self):
        variante = {"campo": "largeImageURL", "assinatura": "a"}
        criterio = {"versao": 1, "minimo": [800, 1280]}
        obj = ProgressoVisual(self.pasta, {"Cena_01"})
        obj.registrar_rejeicao(rejeicao("pixabay", 77, variante, "resolucao", criterio, (720, 1280)))
        novo = ProgressoVisual(self.pasta, {"Cena_01"})
        self.assertTrue(novo.ja_rejeitado("pixabay", 77, variante, criterio))
        self.assertFalse(novo.ja_rejeitado("pixabay", 77, {**variante, "assinatura": "b"}, criterio))
        self.assertFalse(novo.ja_rejeitado("pixabay", 77, variante, {**criterio, "versao": 2}))
        self.assertEqual(novo.rejeicoes[0]["dimensoes_recebidas"], [720, 1280])

    def test_triagem_clip_indisponivel_e_perfis(self):
        regras = self.config["compatibilidade_visual"]
        candidato = {"tags": "smoking tobacco, meditation, mountain landscape"}
        self.assertEqual(triagem_metadados(candidato, {}, regras)["sinais"], ["smoking tobacco"])
        self.assertEqual(triagem_metadados(candidato, {"pesquisa_imagem": "smoking tobacco"}, regras)["sinais"], [])
        self.assertEqual(triagem_metadados({"tags":"smoking"}, {}, regras)["sinais"], [])
        tech = carregar_configuracao("techmind_wealth")
        self.assertEqual(triagem_metadados(candidato, {}, tech["compatibilidade_visual"])["sinais"], [])
        def ausente():
            raise FileNotFoundError()
        estado = CompatibilidadeVisual(regras, {}, carregar=ausente).avaliar(Image.new("RGB", (20, 40)), {})
        self.assertEqual(estado, {"estado":"nao_realizada","motivo":"FileNotFoundError"})
        self.assertEqual(self.regra["intervalo_requisicoes_segundos"], 5)
        self.assertEqual(politica_coleta({**self.config,"coleta_visual":{
            **self.config["coleta_visual"],"provedores":{"pixabay":{"intervalo_requisicoes_segundos":9}}
        }},"pixabay")["intervalo_requisicoes_segundos"], 9)

    def test_fluxo_com_downloads_mockados_rejeicao_e_retomada(self):
        root = Path(__file__).resolve().parent.parent
        project, bank = self.pasta / "video", self.pasta / "banco"
        project.mkdir()
        registros = []
        for i in (1, 2):
            registros.append({"pasta":f"Cena_{i:02}","duracao_segundos":2,"pesquisa_imagem":f"consulta {i}"})
        gravar_json(project / "manifest.json", {"video":"fixture","cenas":registros,"publicacao":{"titulo":"Tema"}})
        perfil = {**self.config,"musical":{"duracao_imagem_segundos":0},"compatibilidade_visual":{"clip":False}}
        argumentos = SimpleNamespace(perfil="despertar_palavra",video="fixture",limite_downloads=1,min_largura=800,min_altura=1280)
        mock_hits = {"hits":[{
            "id":i,"imageWidth":1200,"imageHeight":2000,"largeImageURL":f"https://pixabay.com/{i}.jpg"
        } for i in (1, 2, 3)]}
        chamados = []
        def baixar(url, limite):
            id_ = int(url.rsplit("/", 1)[-1].split(".")[0])
            chamados.append(id_)
            imagem = Image.new("RGB", (720 if id_==1 else 800,1280),(id_*35,20,40))
            payload = io.BytesIO()
            imagem.save(payload,"JPEG")
            return payload.getvalue()
        def rede(*args):
            return RedeVisual(*args, agora=self.clock.agora, dormir=self.clock.dormir)
        with patch("automatico_visual.buscar", return_value=mock_hits), patch("automatico_visual._baixar", side_effect=baixar), patch("automatico_visual.RedeVisual",side_effect=rede):
            for _ in range(3):
                _coletar(argumentos,perfil,"nao-usada",root,project,bank,bank/"saida")
        self.assertEqual(chamados,[1,2,3])
        lotes=ler_json(bank/"saida"/"relatorio.json",[])
        self.assertEqual({r["pasta"] for r in lotes},{"Cena_01","Cena_02"})
        self.assertTrue(all(r["validacao_semantica"]["estado"]=="nao_realizada" and not r["liberado_producao"] for r in lotes))
        rejeicoes=ler_json(bank/".historico_visual"/"rejeicoes_tecnicas.json",[])
        self.assertEqual([r["id"] for r in rejeicoes],[1])

    def test_plano_biblico_inalterado(self):
        root = Path(__file__).resolve().parent.parent
        doc = json.loads((root / "B003_Referencia.json").read_text(encoding="utf-8"))
        items, grupos = plano(doc, self.config["musical"])
        self.assertEqual((len(items), [len(g) for g in grupos]), (19, [4, 3, 3, 3, 3, 3]))
        self.assertEqual([g[0] for g in grupos], list(range(6)))



class TestesColetaIntegral(unittest.TestCase):
    setUp = TestesOffline.setUp
    def executar_coleta(self, quantidade, candidatos, limite, completo, falhar=False):
        from unittest.mock import Mock
        pasta = self.pasta / "tema"
        banco = self.pasta / "banco"
        pasta.mkdir(exist_ok=True)
        gravar_json(pasta / "manifest.json", {
            "cenas": [{"pasta": f"Cena_{i:02}", "duracao_segundos": 2, "pesquisa_imagem": "natureza"}
                      for i in range(1, quantidade + 1)]
        })
        config = {
            **self.config, "musical":{"duracao_imagem_segundos":0},
            "identidade_visual":{"resolucao_preferencial":{"largura":800,"altura":1280}},
            "compatibilidade_visual":{"clip":False},
            "coleta_visual":{**self.config["coleta_visual"],"max_tentativas_completo":limite},
        }
        args = SimpleNamespace(
            perfil="despertar_palavra", video="fixture", limite_downloads=3,
            min_largura=800, min_altura=1280, completo=completo
        )
        hits = {"hits":[{"id": i, "imageWidth":800, "imageHeight":1280,
                         "largeImageURL":f"https://pixabay.com/{i}.jpg"}
                        for i in range(1,candidatos+1)]}
        def baixar(url, limite):
            if falhar:
                raise erro_http(403)
            id_ = int(url.rsplit("/",1)[-1][:-4])
            imagem = Image.new("RGB",(800,1280),(id_*35,20,40))
            raw=io.BytesIO()
            imagem.save(raw,"JPEG")
            return raw.getvalue()
        def rede(*a):
            return RedeVisual(*a, agora=self.clock.agora, dormir=self.clock.dormir)
        downloads=Mock(side_effect=baixar)
        buscando=Mock(return_value=hits)
        with patch("automatico_visual.buscar", buscando), patch("automatico_visual._baixar", downloads), patch("automatico_visual.RedeVisual",side_effect=rede):
            codigo=_coletar(args,config,"simulada",self.pasta,pasta,banco,banco/"saida")
        registros=ler_json(banco/"saida"/"relatorio.json",[])
        return codigo,registros,downloads.call_count,buscando.call_count

    def test_completo_ultrapassa_lote_e_reconcilia(self):
        codigo, reg, chamados, _ = self.executar_coleta(5,5,10,False)
        self.assertEqual((codigo,len(reg),chamados),(0,3,3))
        codigo, reg, chamados, consultas = self.executar_coleta(5,5,10,True)
        self.assertEqual((codigo,len(reg),chamados,consultas),(0,5,2,1))
        self.assertEqual(self.executar_coleta(5,5,10,True)[2:],(0,0))

    def test_candidatos_insuficientes(self):
        codigo, reg, chamados, _ = self.executar_coleta(5,2,10,True)
        self.assertEqual((codigo,len(reg),chamados),(2,2,2))

    def test_orcamento_esgotado(self):
        codigo, reg, chamados, _ = self.executar_coleta(5,5,2,True)
        self.assertEqual((codigo,len(reg),chamados),(3,2,2))

    def test_ultima_tentativa_pode_concluir(self):
        codigo, reg, chamados, _ = self.executar_coleta(2,2,2,True)
        self.assertEqual((codigo,len(reg),chamados),(0,2,2))

    def test_falha_operacional_nao_vira_incompleto(self):
        with self.assertRaisesRegex(RuntimeError,"HTTP 403"):
            self.executar_coleta(2,2,10,True,falhar=True)

    def test_orcamento_integral_invalido(self):
        for limite in (0,-1,True,1.5,"10"):
            with self.assertRaisesRegex(ValueError,"inteiro positivo"):
                self.executar_coleta(2,2,limite,True)



    def test_completo_37_imagens_seis_consultas(self):
        root=Path(__file__).resolve().parent.parent
        banco=self.pasta/"banco"
        tema=self.pasta/"tema"
        tema.mkdir()
        m={"cenas":[{"pasta":f"Cena_{i:02}","duracao_segundos":11,"pesquisa_imagem":f"consulta {i}"}
                    for i in range(1,7)]}
        gravar_json(tema/"manifest.json",m)
        config={**self.config,"compatibilidade_visual":{"clip":False}}
        items, grupos=plano(m,config["musical"])
        self.assertEqual((len(items),list(map(len,grupos))),(37,[7,6,6,6,6,6]))
        args=SimpleNamespace(perfil="despertar_palavra",video="fixture",limite_downloads=3,
                             min_largura=800,min_altura=1280,completo=True)
        chamados=[]
        consultas=[]
        def hits(key, q, limite, *a, **kw):
            self.assertEqual(limite,20)
            consultas.append(q)
            n=int(q.rsplit(" ",1)[1])
            return {"hits":[{"id":n*20+j,"imageWidth":800,"imageHeight":1280,
                             "largeImageURL":f"https://pixabay.com/{n*20+j}.jpg"}
                            | {"imageWidth":1080,"imageHeight":1920} for j in range(20)]}
        def baixar(url, limite):
            n=int(url.rsplit("/",1)[-1][:-4])
            chamados.append(n)
            foto=Image.new("RGB",(800,1280))
            foto.paste(((n*13)%211, (n*29)%223, (n*53)%227),(0,0,800,1280))
            raw=io.BytesIO()
            foto.save(raw,"JPEG")
            return raw.getvalue()
        def rede(*a):
            return RedeVisual(*a, agora=self.clock.agora, dormir=self.clock.dormir)
        with patch("automatico_visual.buscar",side_effect=hits),patch("automatico_visual._baixar",side_effect=baixar),patch("automatico_visual.RedeVisual",side_effect=rede):
            for _ in range(2):
                self.assertEqual(_coletar(args,config,"mock",root,tema,banco,banco/"saida"),0)
        rows=ler_json(banco/"saida"/"relatorio.json",[])
        self.assertEqual((len(rows),len(chamados),len(consultas)),(37,37,6))
        self.assertEqual(len({r["sha256_jpeg"] for r in rows}),37)
        self.assertTrue(all(not r["liberado_producao"] for r in rows))

    def test_reconciliacao_mudanca_local_e_pendencia(self):
        from persistencia_visual import assinaturas
        pasta=self.pasta/"reconciliacao"
        a={"versao":2,"minimo":[800,1280],"consulta":"A","perfil":"biblico"}
        b={**a,"consulta":"B","contexto":{"titulo":"novo"},"clip":{"modelo":"outro"}}
        p=ProgressoVisual(pasta,{"Cena_01"})
        p.salvar("Cena_01",Image.new("RGB",(30,50)),{"id":1,"largura":30,"altura":50,"criterios":a})
        chamados=[]
        def reavaliar(registro,caminho,atual):
            chamados.append((caminho,atual))
            return registro,"revalidado_localmente"
        p.reconciliar({"Cena_01":b},reavaliar)
        self.assertEqual(len(chamados),1)
        self.assertEqual(p.validos["Cena_01"]["assinaturas"],assinaturas(b))
        nova=ProgressoVisual(pasta,{"Cena_01"})
        nova.reconciliar({"Cena_01":b},reavaliar)
        self.assertEqual(len(chamados),1)
        c={**b,"minimo":[900,1400]}
        nova.reconciliar({"Cena_01":c},lambda *args:(None,"evidencia_insuficiente"))
        self.assertEqual(nova.validos,{})

    def test_historico_compartilhado_e_duplicidade(self):
        banco=self.pasta/"banco"
        a=ProgressoVisual(banco/"a",{"Cena"},banco)
        b=ProgressoVisual(banco/"b",{"Cena"},banco)
        v={"campo":"derivado"}
        c={"versao":2,"minimo":[800,1280],"perfil":"biblico"}
        a.registrar_rejeicao(rejeicao("pixabay",1,v,"resolucao_ou_orientacao_insuficiente",c))
        self.assertTrue(b.ja_rejeitado("pixabay",1,v,{**c,"perfil":"techmind"}))
        self.assertFalse(b.ja_rejeitado("pixabay",1,v,{**c,"minimo":[900,1400]}))
        a.registrar_rejeicao({**rejeicao("pixabay",2,v,"duplicado_no_projeto",c),"duplicado_sha256":"ativo"})
        self.assertTrue(a.ja_rejeitado("pixabay",2,v,c,{"ativo"}))
        self.assertFalse(a.ja_rejeitado("pixabay",2,v,c,set()))
        self.assertFalse(b.ja_rejeitado("pixabay",2,v,c,{"ativo"}))

    def test_404_410_somente_download_e_expiracao(self):
        from rede_visual import VarianteIndisponivel
        p=ProgressoVisual(self.pasta/"itens",set())
        for codigo in (404,410):
            def fail():
                raise erro_http(codigo)
            with self.assertRaises(VarianteIndisponivel):
                self.rede.executar("download",fail)
            with self.assertRaisesRegex(RuntimeError,"em pesquisa"):
                self.rede.executar("pesquisa",fail)
            p.registrar_indisponibilidade("pixabay",codigo,"v",codigo,0,24)
            self.assertTrue(p.variante_indisponivel("pixabay",codigo,"v",23))
            self.assertFalse(p.variante_indisponivel("pixabay",codigo,"v",24))


    def test_migracao_sem_assinatura_nao_implica_aprovacao(self):
        p=ProgressoVisual(self.pasta,{"Cena_01"})
        p.salvar("Cena_01",Image.new("RGB",(30,50)),{"id":1,"largura":30,"altura":50})
        p.reconciliar({"Cena_01":{"versao":2}},lambda *args:(None,"evidencia_insuficiente"))
        self.assertEqual(p.validos,{})
        self.assertEqual(len(p.registros),1)
        self.assertTrue((self.pasta/p.registros[0]["arquivo"]).is_file())

    def test_diario_antes_do_link_e_apos_confirmacao(self):
        p=ProgressoVisual(self.pasta,{"Cena_01"})
        foto=Image.new("RGB",(30,50))
        registro={"id":1,"largura":30,"altura":50}
        with patch("persistencia_visual.os.link",side_effect=OSError("antes do link")):
            with self.assertRaises(OSError):
                p.salvar("Cena_01",foto,registro)
        novo=ProgressoVisual(self.pasta,{"Cena_01"})
        novo.reconciliar()
        self.assertEqual(novo.validos,{})
        self.assertFalse(novo.diario.exists())
        novo.salvar("Cena_01",foto,registro)
        gravar_json(novo.diario,novo.validos["Cena_01"])
        novo.reconciliar()
        self.assertEqual(len(novo.registros),1)
        self.assertFalse(novo.diario.exists())

    def test_concorrencia_real_no_historico_compartilhado(self):
        banco=self.pasta/"banco"
        base=ProgressoVisual(banco/"a",set(),banco)
        code="""
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from persistencia_visual import ProgressoVisual,rejeicao,BloqueioOcupado
banco=Path(sys.argv[2])
obj=ProgressoVisual(banco/'b',set(),banco)
try:
    obj.registrar_rejeicao(rejeicao('pixabay',2,'v','imagem_invalida',{'versao':2}))
except BloqueioOcupado:
    print('ocupado')
else:
    print('gravado')
"""
        base.registrar_rejeicao(rejeicao("pixabay",1,"v","imagem_invalida",{"versao":2}))
        args=[sys.executable,"-I","-B","-c",code,str(Path(__file__).resolve().parent),str(banco)]
        with bloqueio(base.compartilhado.with_suffix(".lock")):
            self.assertEqual(subprocess.check_output(args).strip(),b"ocupado")
        self.assertEqual(subprocess.check_output(args).strip(),b"gravado")
        self.assertEqual([r["id"] for r in ler_json(base.compartilhado,[])],[1,2])


if __name__ == "__main__":
    unittest.main(verbosity=2)
