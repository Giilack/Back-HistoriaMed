"""
Genera los planes de Apache JMeter 5.6.3 de HistoriaMed:

  HistoriaMed_carga.jmx  -> carga y duración (soak), modelo cerrado: usuarios concurrentes con tiempo de pensar.
                            Grupo "base" desde el inicio + grupo "escalón" que se suma y se mantiene (5 -> 20).
  HistoriaMed_estres.jmx -> estrés y punto de quiebre, modelo abierto: llegadas por segundo en escalones crecientes
                            (Open Model Thread Group de JMeter 5.5+); cada llegada es un médico que hace 4 peticiones.

Peticiones (las mismas de la prueba de Artillery del Avance 3): buscar paciente, citas del día, CIE-10, medicamento.
La contraseña nunca se escribe en el plan: se pasa al ejecutar con -Jclave=...
"""
import os
from xml.sax.saxutils import escape

AQUI = os.path.dirname(os.path.abspath(__file__))


def e(texto):
    return escape(texto, {'"': "&quot;"})


def s(nombre, valor):
    return f'<stringProp name="{nombre}">{e(str(valor))}</stringProp>'


def b(nombre, valor):
    return f'<boolProp name="{nombre}">{"true" if valor else "false"}</boolProp>'


def http(nombre, ruta, metodo="GET", cuerpo=None, hijos=""):
    args = ""
    if cuerpo is not None:
        args = f'''{b("HTTPSampler.postBodyRaw", True)}
        <elementProp name="HTTPsampler.Arguments" elementType="Arguments"><collectionProp name="Arguments.arguments">
          <elementProp name="" elementType="HTTPArgument">{b("HTTPArgument.always_encode", False)}{s("Argument.value", cuerpo)}{s("Argument.metadata", "=")}</elementProp>
        </collectionProp></elementProp>'''
    return f'''<HTTPSamplerProxy guiclass="HttpTestSampleGui" testclass="HTTPSamplerProxy" testname="{e(nombre)}">
        {s("HTTPSampler.path", ruta)}{s("HTTPSampler.method", metodo)}{b("HTTPSampler.follow_redirects", True)}{b("HTTPSampler.use_keepalive", True)}
        {args}
      </HTTPSamplerProxy>
      <hashTree>{hijos}</hashTree>'''


def groovy(nombre, codigo, tipo="JSR223PostProcessor"):
    return f'''<{tipo} guiclass="TestBeanGUI" testclass="{tipo}" testname="{e(nombre)}">
        {s("scriptLanguage", "groovy")}{s("cacheKey", "true")}{s("parameters", "")}{s("filename", "")}{s("script", codigo)}
      </{tipo}><hashTree/>'''


LOGIN_CUERPO = '{"username":"${__P(usuario,dr.diaz)}","password":"${__P(clave)}"}'
LEER_TOKEN = '''<JSONPostProcessor guiclass="JSONPostProcessorGui" testclass="JSONPostProcessor" testname="Leer token">
        {}{}{}{}
      </JSONPostProcessor><hashTree/>'''.format(s("JSONPostProcessor.referenceNames", "token"),
                                                s("JSONPostProcessor.jsonPathExprs", "$.accessToken"),
                                                s("JSONPostProcessor.match_numbers", "1"),
                                                s("JSONPostProcessor.defaultValues", "SIN_TOKEN"))
GUARDAR_TOKEN = groovy("Compartir token con todos los usuarios",
                       'if (vars.get("token") != "SIN_TOKEN") { props.put("token", vars.get("token")) }')


def login(nombre):
    return http(nombre, "/api/auth/login", "POST", LOGIN_CUERPO, LEER_TOKEN + GUARDAR_TOKEN)


def trabajo(pausa=True):
    """Lo que hace un médico: 4 consultas con el token compartido."""
    temporizador = f'''<ConstantTimer guiclass="ConstantTimerGui" testclass="ConstantTimer" testname="Tiempo de pensar">
        {s("ConstantTimer.delay", "${__P(pausa,1000)}")}</ConstantTimer><hashTree/>''' if pausa else ""
    return f'''<HeaderManager guiclass="HeaderPanel" testclass="HeaderManager" testname="Token del médico">
        <collectionProp name="HeaderManager.headers"><elementProp name="" elementType="Header">
          {s("Header.name", "Authorization")}{s("Header.value", "Bearer ${__P(token)}")}</elementProp></collectionProp>
      </HeaderManager><hashTree/>
      {temporizador}
      <ResponseAssertion guiclass="AssertionGui" testclass="ResponseAssertion" testname="Debe responder 200">
        <collectionProp name="Asserion.test_strings">{s("49586", "200")}</collectionProp>
        {s("Assertion.test_field", "Assertion.response_code")}{b("Assertion.assume_success", False)}<intProp name="Assertion.test_type">8</intProp>
      </ResponseAssertion><hashTree/>
      <DurationAssertion guiclass="DurationAssertionGui" testclass="DurationAssertion" testname="Responder en menos de 2 s (umbral del SLA)">
        {s("DurationAssertion.duration", "${__P(umbral_ms,2000)}")}
      </DurationAssertion><hashTree/>
      {http("01 Buscar paciente", "/api/pacientes?q=${__groovy(['Quispe'\\,'Mamani'\\,'Rojas'\\,'Torres'][new Random().nextInt(4)],)}")}
      {http("02 Citas del día", "/api/citas?fecha=${__time(yyyy-MM-dd,)}")}
      {http("03 Buscar CIE-10", "/api/cie10?q=${__RandomString(1,EIJKR,)}")}
      {http("04 Buscar medicamento", "/api/medicamentos?q=${__RandomString(1,AIOP,)}")}'''


def grupo(nombre, hilos, rampa, duracion, retraso="0"):
    return f'''<ThreadGroup guiclass="ThreadGroupGui" testclass="ThreadGroup" testname="{e(nombre)}">
        {s("ThreadGroup.on_sample_error", "continue")}
        <elementProp name="ThreadGroup.main_controller" elementType="LoopController" guiclass="LoopControlPanel" testclass="LoopController">
          {s("LoopController.loops", "-1")}{b("LoopController.continue_forever", False)}</elementProp>
        {s("ThreadGroup.num_threads", hilos)}{s("ThreadGroup.ramp_time", rampa)}{b("ThreadGroup.scheduler", True)}
        {s("ThreadGroup.duration", duracion)}{s("ThreadGroup.delay", retraso)}{b("ThreadGroup.delayedStart", True)}
        {b("ThreadGroup.same_user_on_next_iteration", True)}
      </ThreadGroup>'''


def oyente(clase_gui, nombre, archivo=""):
    """Listener de JMeter (ResultCollector). Con archivo, además guarda cada petición en un .jtl (CSV)."""
    return f'''<ResultCollector guiclass="{clase_gui}" testclass="ResultCollector" testname="{e(nombre)}">
        {b("ResultCollector.error_logging", False)}{s("filename", archivo)}
      </ResultCollector><hashTree/>'''


# Tablas que JMeter (GUI) llena en vivo durante la prueba + archivo con cada petición (resultados.jtl)
OYENTES = (oyente("SummaryReport", "Resumen en vivo (Summary Report)")
           + oyente("StatVisualizer", "Reporte agregado (Aggregate Report: promedio, p90, p95, p99, error, rendimiento)")
           + oyente("TableVisualizer", "Cada petición con su hora (View Results in Table)")
           + oyente("SimpleDataWriter", "Guardar cada petición en el archivo de resultados",
                    "${__P(archivo,resultados.jtl)}"))


def plan(nombre, descripcion, cuerpo):
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<!-- {e(descripcion)} Generado por generar_planes.py. La contraseña se pasa con -Jclave (no se guarda aquí). -->
<jmeterTestPlan version="1.2" properties="5.0" jmeter="5.6.3">
  <hashTree>
    <TestPlan guiclass="TestPlanGui" testclass="TestPlan" testname="{e(nombre)}">
      {b("TestPlan.functional_mode", False)}{b("TestPlan.serialize_threadgroups", False)}
      <elementProp name="TestPlan.user_defined_variables" elementType="Arguments" guiclass="ArgumentsPanel" testclass="Arguments"><collectionProp name="Arguments.arguments"/></elementProp>
    </TestPlan>
    <hashTree>
      <ConfigTestElement guiclass="HttpDefaultsGui" testclass="ConfigTestElement" testname="Servidor HistoriaMed">
        {s("HTTPSampler.domain", "${__P(host,localhost)}")}{s("HTTPSampler.port", "${__P(puerto,8080)}")}
        {s("HTTPSampler.protocol", "${__P(protocolo,http)}")}{s("HTTPSampler.connect_timeout", "10000")}{s("HTTPSampler.response_timeout", "30000")}
        <elementProp name="HTTPsampler.Arguments" elementType="Arguments"><collectionProp name="Arguments.arguments"/></elementProp>
      </ConfigTestElement><hashTree/>
      <HeaderManager guiclass="HeaderPanel" testclass="HeaderManager" testname="Cabeceras comunes">
        <collectionProp name="HeaderManager.headers">
          <elementProp name="" elementType="Header">{s("Header.name", "Content-Type")}{s("Header.value", "application/json")}</elementProp>
          <elementProp name="" elementType="Header">{s("Header.name", "User-Agent")}{s("Header.value", "JMeter-HistoriaMed-pruebas")}</elementProp>
        </collectionProp>
      </HeaderManager><hashTree/>
      <SetupThreadGroup guiclass="SetupThreadGroupGui" testclass="SetupThreadGroup" testname="Preparación: iniciar sesión">
        {s("ThreadGroup.on_sample_error", "stoptest")}
        <elementProp name="ThreadGroup.main_controller" elementType="LoopController" guiclass="LoopControlPanel" testclass="LoopController">
          {s("LoopController.loops", "1")}{b("LoopController.continue_forever", False)}</elementProp>
        {s("ThreadGroup.num_threads", "1")}{s("ThreadGroup.ramp_time", "1")}
      </SetupThreadGroup>
      <hashTree>{login("00 Iniciar sesión (médico)")}</hashTree>
      {cuerpo}
      {OYENTES}
    </hashTree>
  </hashTree>
</jmeterTestPlan>
'''


renovar = grupo("Renovar token cada 20 min (vence a los 30)", "1", "1", "${__P(duracion,300)}") + f'''
      <hashTree>
        <ConstantTimer guiclass="ConstantTimerGui" testclass="ConstantTimer" testname="Esperar 20 min">{s("ConstantTimer.delay", "1200000")}</ConstantTimer><hashTree/>
        {login("00 Renovar sesión")}
      </hashTree>'''

carga = plan("HistoriaMed - Carga y duración",
             "HistoriaMed: prueba de CARGA y de DURACIÓN (soak), modelo cerrado.",
             renovar
             + grupo("Médicos base", "${__P(base,5)}", "${__P(rampa_base,10)}", "${__P(duracion,300)}")
             + f"<hashTree>{trabajo()}</hashTree>"
             + grupo("Médicos escalón (se suman y se mantienen)", "${__P(escalon,0)}", "${__P(rampa_escalon,60)}",
                     "${__jexl3(${__P(duracion,300)} - ${__P(inicio_escalon,60)},)}", "${__P(inicio_escalon,60)}")
             + f"<hashTree>{trabajo()}</hashTree>")

abierto = f'''<OpenModelThreadGroup guiclass="OpenModelThreadGroupGui" testclass="OpenModelThreadGroup" testname="Médicos que llegan (escalones de llegadas por segundo)">
        {s("OpenModelThreadGroup.schedule", "${__P(perfil,rate(5/sec) random_arrivals(60 sec) rate(5/sec))}")}
        {s("OpenModelThreadGroup.random_seed", "")}
        {s("ThreadGroup.on_sample_error", "continue")}
      </OpenModelThreadGroup>
      <hashTree>{trabajo(pausa=False)}</hashTree>'''

estres = plan("HistoriaMed - Estrés y punto de quiebre",
              "HistoriaMed: prueba de ESTRÉS y PUNTO DE QUIEBRE, modelo abierto (llegadas por segundo).",
              abierto)

for nombre, contenido in (("HistoriaMed_carga.jmx", carga), ("HistoriaMed_estres.jmx", estres)):
    with open(os.path.join(AQUI, nombre), "w", encoding="utf-8") as f:
        f.write(contenido)
    print("generado", nombre)
