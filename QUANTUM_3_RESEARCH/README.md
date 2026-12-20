# Quantum · Código e investigación

Esta rama reúne el código de Quantum, el Command Center, las bibliotecas de NanoJev con el motor cuantitativo Rust y el estudio de viabilidad de una variante cripto. La publicación es para revisión. Los identificadores operativos se han reemplazado por marcadores ficticios. Los permisos y las memorias de ejecución permanecen fuera del repositorio.

| Componente | Acceso |
|---|---|
| Estudio de criptomonedas | [Informe y limitaciones](nanojev_cripto_viabilidad_20261219/INFORME.md) · [Directorio del estudio](nanojev_cripto_viabilidad_20261219/) |
| NanoJev | [Modelo y entrenamiento](quantum_neural_rust/nanojev/) · [Experiencias](quantum_neural_rust/research/experiences.py) |
| Quantum Neural Rust | [Motor](quantum_neural_rust/rust_core/) · [Pruebas](quantum_neural_rust/tests/) |
| Geometry | [Investigación y comparación virtual](nanojev_geometry_intelligence/) |
| Runtime | [Implementación de laboratorio V0.2](quantum_rust_runtime_v02/) |
| Quantum | [Ejecución](../execution/) · [Riesgo](../risk/) · [Command Center](../command_center/) |

## Verificación pública

Desde la raíz del repositorio, con Python 3.12 o posterior y sin dependencias externas, ejecuta

```powershell
python -I -B QUANTUM_3_RESEARCH/nanojev_cripto_viabilidad_20261219/verificar_publicacion.py
```

El comando comprueba las huellas del estudio y contrasta los recuentos diarios, mensuales, por instrumento y por período. Se identificaron 166.523 ejemplos utilizables en 85.699 instantes. Son observaciones históricas con posible dependencia. La viabilidad técnica no acredita una rentabilidad ni implica que se haya entrenado una red para cripto.

La reconstrucción desde cotizaciones requiere el archivo privado, los metadatos originales y la instalación descrita en el laboratorio. No se distribuyen los ticks, los pesos, las bases, los diarios, los entornos virtuales, las credenciales ni las autorizaciones de las cuentas. Algunos scripts apuntan a esos recursos locales y otros incluyen conectores. La comprobación anterior trabaja solo con los agregados publicados y no inicia conectores ni modelos.

## Pruebas del motor

Para las pruebas del núcleo se utilizó Python 3.12 con las bibliotecas del entorno [requirements.txt](quantum_neural_rust/requirements.txt), la extensión local [quantum_rust_core](quantum_neural_rust/rust_core/) y PyTorch en CPU. La lista de versiones describe el entorno original de Windows. La extensión se compila con Maturin dentro de un entorno virtual. Desde la carpeta `quantum_neural_rust`, con la extensión ya instalada, el subconjunto autónomo de pruebas se ejecuta con

```powershell
python -B -m pytest -p no:cacheprovider -q tests/test_lab.py tests/test_integrity.py -k "not (budget or partition or ledger or no_future or vault or persistence or balances or maturity or stress or reloaded_scores or mechanism)"
```

Los casos restantes requieren la configuración del laboratorio o sus resultados privados. Los ensayos no envían órdenes.
