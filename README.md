# UNSM Tool Designer

UNSM(초음파 나노표면개질)용 **부스터 단품(모드 A)** 및 **혼 + 팁 바디 + 초경 툴팁 조립품(모드 B)**의 공진주파수를 자동 해석·튜닝하고, **3D STEP / 2D DXF 도면 / PDF 해석 리포트**를 생성하는 Python + Streamlit 웹 애플리케이션입니다.

## 주요 기능

- **1D 파동방정식 초기 설계** (`core/analytical_1d.py`): 반파장($\lambda/2$) 길이 및 스텝혼 이론 증폭비 계산
- **3D 파라메트릭 CAD** (`core/cad_generator.py`): `CadQuery` 기반 부스터 일체형 마디 플랜지·릴리프 홈·스패너 자리·탭 카운터싱크 및 혼+팁+초경(`WC`) 어셈블리 STEP 생성
- **3D FEA 모달 해석** (`core/fea_solver.py`): `Gmsh` Conformal `C3D10` 메쉬 (`Fragment` 공유 절점) + `CalculiX (ccx, SOLVER=SPOOLES)` 자유-자유 고유진동수 해석
- **자동 공진주파수 최적화** (`core/optimizer.py`): Secant Method 기반 $\pm 50\text{ Hz}$ 수렴, 튜닝 민감도(`df/dL`) 산출, 해석용(`L_tuned`)·제작용(`L_raw = L_tuned + 교정여유`) STEP 이원화 출력
- **2D 도면 & 리포트 생성** (`core/drawing_generator.py`): `ezdxf` A3 2D 도면(`.dxf`) 및 `ReportLab` 2페이지 리포트(`.pdf`)
- **웹 UI** (`app.py`): `Streamlit` 기반 파라미터 설정, 살두께 부족 경고 연동, 변위 분포 그래프 및 일괄 다운로드

## 로컬 실행 (Windows)

```powershell
py -3.13 check_env.py
py -3.13 -m streamlit run app.py
```

## Vercel 배포 안내

루트의 `Dockerfile.vercel`을 통해 Vercel 컨테이너 런타임(`calculix-ccx`, `CadQuery`, `Gmsh`, `NanumGothic` 포함)으로 배포할 수 있습니다.

1. Vercel Dashboard → **Add New Project** → GitHub 저장소 `designmecham-code/tool-designer` Import
2. Vercel이 루트의 `Dockerfile.vercel`을 자동 인식하여 컨테이너 이미지를 빌드·배포합니다.
3. **참고 사항**:
   - Vercel Hobby 플랜(2 GB RAM / 최대 300s 실행) 대비 대용량 3D FEA 메쉬 최적화는 연산량이 크므로, 필요 시 Vercel **Pro** 플랜(Performance 4 GB / 2 vCPU, 최대 800s) 또는 WebSocket이 활성화된 Fluid Compute 환경을 권장합니다.
   - 컨테이너 인스턴스는 Stateless이므로, 생성된 파일은 UI의 다운로드 버튼으로 즉시 내려받습니다.
