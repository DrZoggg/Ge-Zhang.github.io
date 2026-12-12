# Pulmonary arterial hypertension: cell states and lineage

**Selected author evidence guide**

[Canonical comparison](https://drgezhang.com/research/pulmonary-hypertension-cell-state-evidence.html)

## Which pulmonary-hypertension studies test modifiable endothelial signaling, describe human EndMT-associated states, track endothelial ancestry, or identify cells recovered from blood?

Compare lung cell states, immune estimates from bulk expression, lineage experiments, blood-culture identity and candidate classifiers. Check whether studies reuse the same lung series.

Match species, sampled compartment, preparation, time and reference population before comparing conclusions.

## What can PAH lung transcriptomics establish about endothelial cell states, lineage and candidate classifiers?

肺组织转录组能为肺动脉高压中的内皮细胞状态、谱系和候选分类器提供哪些证据？

**Selected papers by research task**

- [Human lung endothelial states and the candidate PETS classifier](https://drgezhang.com/papers/doi-10-1186-s10020-024-00963-z.html) · [10.1186/s10020-024-00963-z](https://doi.org/10.1186/s10020-024-00963-z)
- [Disulfidptosis-related expression clusters and inferred immune composition](https://drgezhang.com/papers/doi-10-1186-s12931-024-02978-w.html) · [10.1186/s12931-024-02978-w](https://doi.org/10.1186/s12931-024-02978-w)

**Source-linked methodological synthesis:** Wu et al. used human lung expression to identify endothelial states associated with endothelial-to-mesenchymal transition (EndMT) and used a separate bulk dataset for internal PETS evaluation. Tuhy et al. compared banked lungs across PAH subtypes and observed stronger epithelial-to-mesenchymal transition gene-set enrichment in vascular endothelial cells in systemic sclerosis-associated PAH than in idiopathic PAH. Interpret both as expression evidence in the sampled tissues. Rodor et al. used permanent endothelial labels in mice to test ancestry at a defined time point. Boyarskaya et al. cite Wu in their Introduction (reference 9) for context on endothelial state changes. The original evidence in Boyarskaya concerns adherent blood cultures. [1](https://link.springer.com/article/10.1186/s10020-024-00963-z#Sec13) [3](https://pmc.ncbi.nlm.nih.gov/articles/PMC12313177/#F3) [5](https://pmc.ncbi.nlm.nih.gov/articles/PMC9400412/) [6](https://pmc.ncbi.nlm.nih.gov/articles/PMC13665573/)

Wu 等用人肺组织表达数据识别与内皮向间充质转变（EndMT）相关的内皮细胞状态，并在另一份整体转录组数据集中对 PETS 进行内部评估。Tuhy 等比较了不同肺动脉高压亚型的库存肺组织，发现系统性硬化相关肺动脉高压血管内皮细胞的上皮向间充质转变基因集富集强于特发性肺动脉高压。这些结果反映了所取组织的表达特征。Rodor 等用小鼠永久内皮标记检验特定时间点的细胞谱系。Boyarskaya 等在引言中引用 Wu（参考文献 9）作为内皮状态变化的背景，其原始结果来自血液来源的贴壁培养。

### Evaluation checklist

- **Wu et al. — Human transcriptional states and a candidate classifier:** Public lung single-cell analyses retained 28,906 cells from three PAH and six control samples. Endothelial trajectories inferred with Slingshot and Monocle2 linked an EC3 state to mesenchymal and extracellular-matrix programs. Bulk analyses and selected hypoxia expression experiments complemented these states and the RARRES2/TC2N PETS classifier. PETS was evaluated through an internal dataset split used in algorithm comparison, which can produce optimistic performance estimates. Pseudotime supplies inferred ordering, not lineage tracing; this study does not establish an externally validated clinical test. [1](https://link.springer.com/article/10.1186/s10020-024-00963-z#Sec13)

- **Which lung expression series did the studies share?:** Wu et al. split GSE117261 to evaluate PETS. Tan et al. name that same series in Methods and Figure 1 for a disulfidptosis analysis. Their abstract lists different accessions. Treat the two reported uses as potentially overlapping until sample identifiers can be matched. [1](https://link.springer.com/article/10.1186/s10020-024-00963-z#Sec13) [7](https://pmc.ncbi.nlm.nih.gov/articles/PMC11465917/#Sec19)

- **Awad et al. — Cell intervention with human disease context:** BMPR2-silenced human pulmonary artery endothelial cells connected increased AKT activation with reduced DLL4/NOTCH1 signaling; total NOTCH1 was unchanged in that comparison. Leniolisib reversed endothelial-marker loss and mesenchymal-marker increases in BMPR2/CAV1-silenced cells. Immobilized DLL4 reduced α-SMA and modestly increased VE-cadherin in IPAH-derived cells. Explanted human lung staining supplied disease-context corroboration, while the perturbations tested signaling in cellular models rather than clinical treatment efficacy. [4](https://pmc.ncbi.nlm.nih.gov/articles/PMC11121464/)

- **Tuhy et al. — Human disease subtype and sample context:** The independent subtype study compared four systemic sclerosis-associated PAH, four idiopathic PAH and four failed-donor control lung specimens. Its Figure 3C compares pathway enrichment by cell type. Interpret the pattern in end-stage, banked lung tissue with possible treatment effects and limited detection of rare populations. This study supports recording subtype and sample preparation when comparing expression states. The PETS classifier requires its own independent evaluation. [3](https://pmc.ncbi.nlm.nih.gov/articles/PMC12313177/#F3) [1](https://link.springer.com/article/10.1186/s10020-024-00963-z#Sec13)

- **Rodor et al. — Lineage-labeled mouse cells at a defined time point:** Permanently labeled Cdh5-lineage lung cells from control and three-week SU5416/hypoxia mice, three animals per group, largely retained endothelial identity. Fewer than 1% of labeled cells expressed Acta2 in either group, without accompanying Col1a1 increase or Cdh5 loss to confirm EndMT. Low-reporter immune/fibroblast clusters suggested contamination. This constrains interpretation at the sampled time and model; it does not exclude transient EndMT or its occurrence in other settings. [5](https://pmc.ncbi.nlm.nih.gov/articles/PMC9400412/)

- **Boyarskaya et al. — Identity of blood-derived adherent cultures:** Four PAH donors’ wedged pulmonary arterial blood yielded adherent cultures studied after 16–20 days. Reported vWF-positive/ACTA2-negative staining and endothelial transcripts accompanied a broad myeloid program, including PTPRC, CD14, SPI1 and IRF8, supporting MAC-like culture identity. HPAEC/HUVEC references did not provide non-PAH MAC controls. Bulk RNA could not distinguish same-cell coexpression from mixtures, and wedged sampling did not establish arterial-wall origin. [6](https://pmc.ncbi.nlm.nih.gov/articles/PMC13665573/)

### How the selected papers contribute

- **[Human lung transcriptional states and the candidate PETS classifier](https://drgezhang.com/papers/doi-10-1186-s10020-024-00963-z.html):** The selected answers explain the two-gene score and the limits of the inferred endothelial trajectory. [1](https://link.springer.com/article/10.1186/s10020-024-00963-z#Sec13)

- **[Disulfidptosis and immune signatures in pulmonary hypertension](https://drgezhang.com/papers/doi-10-1186-s12931-024-02978-w.html):** Tan et al. grouped 58 pulmonary hypertension profiles into clusters of 48 and 10 (Results, paragraph accompanying Figure 3E). The smaller cluster had higher CIBERSORT estimates for follicular helper T cells, activated NK cells and activated dendritic cells (Supplementary Figure S3). [7](https://pmc.ncbi.nlm.nih.gov/articles/PMC11465917/#Sec19)

### Lung transcriptome analyses by biological question and unit of evidence

| Paper / design | Population | Endpoint / horizon | Validation | Reported evaluation | Original source |

| --- | --- | --- | --- | --- | --- |

| [Assessing personalized molecular portraits underlying endothelial-to-mesenchymal transition within pulmonary arterial hypertension](https://drgezhang.com/papers/doi-10-1186-s10020-024-00963-z.html); Single-cell and bulk transcriptomic analyses | Lung single-cell dataset: three PAH and six control samples. Separate bulk analyses informed the classifier. | Inferred endothelial states and a candidate molecular classifier. | GSE117261 was split 7:3. The authors repeated tenfold cross-validation 10 times in the discovery partition and compared the algorithms in the testing partition of the same dataset. | The score uses RARRES2 and TC2N expression. The reviewed answer below gives its reported coefficients. | [10.1186/s10020-024-00963-z](https://doi.org/10.1186/s10020-024-00963-z) [1](https://link.springer.com/article/10.1186/s10020-024-00963-z#Sec13) |

| [Exploring the diagnostic and immune infiltration roles of disulfidptosis related genes in pulmonary hypertension](https://drgezhang.com/papers/doi-10-1186-s12931-024-02978-w.html); Bulk expression clustering and immune deconvolution | The Methods section reports 58 pulmonary hypertension profiles and 25 controls in GSE117261. Clustering used the 58 disease profiles. | Expression subgroups and inferred relative immune-cell proportions. | The comparison is within one series. Direct measurements would be needed to establish cell counts or ongoing cell death. | Cluster 1 contained 48 profiles and cluster 2 contained 10 (Results, paragraph accompanying Figure 3E). | [10.1186/s12931-024-02978-w](https://doi.org/10.1186/s12931-024-02978-w) [7](https://pmc.ncbi.nlm.nih.gov/articles/PMC11465917/#Sec19) |

Keep the single-cell trajectories separate from the bulk analyses. The shared accession concerns the PETS split and the expression screen. The two papers address different outcomes and supply no direct comparison of classifier performance. [1](https://link.springer.com/article/10.1186/s10020-024-00963-z#Sec13) [7](https://pmc.ncbi.nlm.nih.gov/articles/PMC11465917/#Sec19)

### Research applications

- **Mechanistic signaling:** Choose cell perturbations for a mechanistic signaling question. [4](https://pmc.ncbi.nlm.nih.gov/articles/PMC11121464/)

- **Human expression and molecular signatures:** Use human transcriptomic states to nominate disease-associated programs and candidate signatures. [1](https://link.springer.com/article/10.1186/s10020-024-00963-z#Sec13)

- **Compare studies of cell death and immunity:** Chen et al. used single-sample gene set enrichment to assess immune signatures in GSE15197 and evaluated marker performance in GSE113439. Their Discussion cites Tan et al. in its opening sentence about disease burden. Cite Tan et al. directly for the comparison of estimated immune proportions across expression clusters. The two analyses use different immune measures. [8](https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0330832#pone.0330832.ref022) [7](https://pmc.ncbi.nlm.nih.gov/articles/PMC11465917/#Sec19)

- **Trace a published citation about endothelial state:** From Boyarskaya’s Introduction paragraph 2, follow reference 9 to the Wu lung study, then Figure 4 to locate the inferred endothelial trajectories. The citing sentence groups EndoMT and senescent switching. In the cited Wu and Awad experiments, endothelial state, proliferation and apoptosis have their own readouts. A claim about senescent switching requires direct evidence for that outcome. [6](https://pmc.ncbi.nlm.nih.gov/articles/PMC13665573/) [1](https://link.springer.com/article/10.1186/s10020-024-00963-z#Sec13) [4](https://pmc.ncbi.nlm.nih.gov/articles/PMC11121464/)

- **External validation of a blood-based signature:** For PETS, first define a blood assay for the candidate markers and freeze its score and threshold before testing an independently recruited cohort with symptomatic controls. Errington et al. provide a separate design example: they carried UK-derived thresholds into the prospective CIPHER serum cohort of 349 patients with pulmonary hypertension and 93 disease controls. For PAH versus disease controls, balanced accuracy was 0.74 with serum miRNA, NT-proBNP, age and sex versus 0.64 with miRNA alone. The result applies to that serum model. [1](https://link.springer.com/article/10.1186/s10020-024-00963-z#Sec13) [2](https://pmc.ncbi.nlm.nih.gov/articles/PMC12173163/#T3)

- **Endothelial ancestry:** Evaluate endothelial ancestry with a lineage label at the stated model/time point. [5](https://pmc.ncbi.nlm.nih.gov/articles/PMC9400412/)

- **Blood-culture identity:** Choose blood-culture identity and comparator controls before making wall-origin or transition claims. [6](https://pmc.ncbi.nlm.nih.gov/articles/PMC13665573/)

- **Controls for experimental lineage studies:** In tractable models, coordinated marker changes within lineage-labeled cells and orthogonal protein/spatial evidence strengthen transition claims; these are proposed checks for future studies. [5](https://pmc.ncbi.nlm.nih.gov/articles/PMC9400412/) [4](https://pmc.ncbi.nlm.nih.gov/articles/PMC11121464/)

### Sources and locators

- [Assessing personalized molecular portraits underlying endothelial-to-mesenchymal transition within pulmonary arterial hypertension](https://link.springer.com/article/10.1186/s10020-024-00963-z#Sec13) · DOI: [10.1186/s10020-024-00963-z](https://doi.org/10.1186/s10020-024-00963-z) — Methods: scRNA-seq data collection (Sec3) and PETS model development (Sec13). Results: cell landscape (Figure 2A), trajectories (Figure 4), bulk expression (Figure 5), pattern genes (Figure 6) and PETS (Figure 7 and Supplementary Table S7). Discussion describes the retrospective design.

- [Diagnostic MicroRNA Signatures to Support Classification of Pulmonary Hypertension](https://pmc.ncbi.nlm.nih.gov/articles/PMC12173163/#T3) · DOI: [10.1161/circgen.124.004862](https://doi.org/10.1161/circgen.124.004862) — Abstract and Table 2: cohort composition. Methods: Study Cohort Details and External Independent Validation. Results: independent CIPHER cohort validation and Table 3. This serum miRNA signature is a separate model from PETS.

- [Lung Single-Cell Transcriptomics Reveal Diverging Pathobiology and Opportunities for Precision Targeting in Scleroderma-Associated Versus Idiopathic Pulmonary Arterial Hypertension](https://pmc.ncbi.nlm.nih.gov/articles/PMC12313177/#F3) · DOI: [10.1161/circgen.124.004936](https://doi.org/10.1161/circgen.124.004936) — Methods and Table 1: four systemic sclerosis-associated PAH, four idiopathic PAH and four failed-donor control specimens. Results Figure 3C: gene-set enrichment by cell type. Discussion: end-stage sampling, possible treatment effects and limited resolution for rare cells.

- [BMPR2 Loss Activates AKT by Disrupting DLL4/NOTCH1 and PPARγ Signaling in Pulmonary Arterial Hypertension](https://pmc.ncbi.nlm.nih.gov/articles/PMC11121464/) · DOI: [10.3390/ijms25105403](https://doi.org/10.3390/ijms25105403) — Results §§2.3–2.4, Figure 3E and Supplementary S2; Figures 5E–F and Supplementary S4; §2.4/Figures 4A–C for NOTCH1 signaling.

- [Single-cell RNA sequencing profiling of mouse endothelial cells in response to pulmonary arterial hypertension](https://pmc.ncbi.nlm.nih.gov/articles/PMC9400412/) · DOI: [10.1093/cvr/cvab296](https://doi.org/10.1093/cvr/cvab296) — Methods §§2.1–2.2; Results §§3.1–3.3, Figure 1C–E and Supplementary S6D–F; Discussion’s EndMT paragraph.

- [Transcriptomic Profiling of Adherent Cells Isolated from Wedged Pulmonary Arterial Blood of Patients with Pulmonary Arterial Hypertension Reveals a Predominantly Myeloid Rather than Endothelial Phenotype](https://pmc.ncbi.nlm.nih.gov/articles/PMC13665573/) · DOI: [10.3390/ijms27198799](https://doi.org/10.3390/ijms27198799) — Introduction paragraph 2, sentence 4 and references 4 and 9 (Awad and Wu). Results §§2.1–2.2, Methods §4.2 and Discussion sampling and limitations 1–5 describe the blood cultures.

- [Exploring the diagnostic and immune infiltration roles of disulfidptosis related genes in pulmonary hypertension](https://pmc.ncbi.nlm.nih.gov/articles/PMC11465917/#Sec19) · DOI: [10.1186/s12931-024-02978-w](https://doi.org/10.1186/s12931-024-02978-w) — Compare the Abstract with Methods, Data source, and Figure 1 for accessions. The paragraph accompanying Figure 3E in Results gives the cluster sizes. See Results and Supplementary Figure S3 for estimated immune proportions.

- [Comprehensive analysis of disulfidptosis-related genes in pulmonary hypertension through machine learning and immune infiltration: Spotlight on USP32 and ZNF655 as key regulators](https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0330832#pone.0330832.ref022) · DOI: [10.1371/journal.pone.0330832](https://doi.org/10.1371/journal.pone.0330832) — Methods, dataset selection and immune analysis. Discussion, opening sentence and reference 22 identify the context in which Chen et al. cite Tan et al.

## Human lung endothelial states and the candidate PETS classifier

### Assessing personalized molecular portraits underlying endothelial-to-mesenchymal transition within pulmonary arterial hypertension

**Authors:** Ruhao Wu; Ge Zhang; Mingzhou Guo; Yue Li; Lu Qin; Tianci Jiang; Pengfei Li; Yu Wang; Ke Wang; Yize Liu; Zhiqiu He; Zhe Cheng

**Year:** 2024 · **Journal:** Molecular Medicine · **Publication type:** Article

[Author evidence page](https://drgezhang.com/papers/doi-10-1186-s10020-024-00963-z.html) · [Formal publication DOI](https://doi.org/10.1186/s10020-024-00963-z) · [BibTeX](https://drgezhang.com/citations/doi-10-1186-s10020-024-00963-z.bib) · [RIS](https://drgezhang.com/citations/doi-10-1186-s10020-024-00963-z.ris) · [CSL JSON](https://drgezhang.com/citations/doi-10-1186-s10020-024-00963-z.csl.json)

### What genes form the final PETS score?

The reported score is 2.6926723 × RARRES2 + 0.7410611 × TC2N expression. It was selected from a broader computationally nominated candidate set.

[Unchanged reviewed answer](https://drgezhang.com/papers/doi-10-1186-s10020-024-00963-z.html#qa-3)

- [KF3](https://drgezhang.com/papers/doi-10-1186-s10020-024-00963-z.html#kf3) — PMC11513636: Results — Identification of EndMT-related modules and genes; Figure 6B–F; main-text description of Table S6. Table S4 has 604 unique gene rows while the main text reports 602 EC3 markers; the discrepant marker count is not used as an accepted quantitative claim here.

- [KF4](https://drgezhang.com/papers/doi-10-1186-s10020-024-00963-z.html#kf4) — PMC11513636: Materials and methods — PETS generated from integrative machine-learning program; Results — Machine learning-based integrative program generates PETS; Figure 7A–D; Additional file 13, Table S7, glmNet row (worksheet row 3, columns B–G). ([Original Table S7 workbook (publisher)](https://static-content.springer.com/esm/art%3A10.1186%2Fs10020-024-00963-z/MediaObjects/10020_2024_963_MOESM13_ESM.xlsx); [Supplement DOI](https://doi.org/10.6084/m9.figshare.27312363.v1))

### Does pseudotime prove that endothelial cells became mesenchymal cells?

No. The ordering of 3,165 endothelial cells is inferred from cross-sectional expression. EndMT-related gene programs support a biological hypothesis, but direct lineage tracing or causal perturbation would be needed to establish cell conversion.

[Unchanged reviewed answer](https://drgezhang.com/papers/doi-10-1186-s10020-024-00963-z.html#qa-2)

- [KF2](https://drgezhang.com/papers/doi-10-1186-s10020-024-00963-z.html#kf2) — PMC11513636: Materials and methods — Pseudotime trajectory inference; Results — Trajectory analyses revealed EndMT in endothelial populations; Figure 4A–G; Figure 5A.

### Reviewed study profile

- **profile type:**
  multicohort_omics
- **study design:**
  Retrospective public single-cell and bulk transcriptome analysis with computational trajectories, co-expression feature selection and internal machine-learning evaluation; targeted hypoxic endothelial-cell and tissue expression experiments
- **evidence type:**
  Human tissue transcriptomic association and classifier development, supported by limited gene-expression experiments rather than causal gene perturbation or a prospective clinical trial
- **population:**
  GSE169471 lung single-cell samples: three PAH and six controls; GSE117261 used for internal classifier development/testing. Cells, donor samples, expression records and experimental systems are distinct units.
- **primary endpoint:**
  PAH-associated endothelial expression states and EndMT-related gene prioritization in retrospective tissue datasets
- **secondary endpoint:**
  Internal discrimination of PAH versus controls by the candidate PETS expression score, with selected gene-expression observations under hypoxia
- **data modalities:**
  - Human lung single-cell RNA sequencing
  - Public bulk lung transcriptomes
  - Pseudotime trajectory inference and co-expression networks
  - Internal machine-learning classification
  - RT-qPCR in human and mouse pulmonary artery endothelial cells
  - Reported chemerin/CD31 tissue immunofluorescence
- **external validation:**
  false
- **scale metrics:**
  - - **label:**
      Single-cell donor samples
    - **value:**
      3 PAH samples and 6 control samples in GSE169471
  - - **label:**
      Cells before and after quality control
    - **value:**
      31,444 initially analyzed; 28,906 retained
  - - **label:**
      Endothelial trajectory subset
    - **value:**
      3,165 cells; EC1, EC2 and EC3 computational states
  - - **label:**
      Candidate expression genes
    - **value:**
      6 EndMT pattern genes; the final PETS score uses RARRES2 and TC2N
  - - **label:**
      Model evaluation
    - **value:**
      9 algorithms; GSE117261 internal discovery/testing split 7:3; tenfold cross-validation repeated 10 times in discovery
- **counting note:**
  No unique participant total is manufactured across cell-level data, donor samples, bulk expression datasets and experiments. The 3,165 endothelial cells are a subset of the retained single-cell population, not additional donors. The 7:3 GSE117261 split is internal evaluation, not an independent external cohort; exact analytical split sizes and experimental replicate counts are not inferred from percentages or plots.

### Complete reviewed evidence scope

- **supports:**
  - PAH-associated endothelial transcriptional heterogeneity and computationally inferred EndMT-related expression programs.
  - A candidate two-gene PETS classifier with internal test-set performance under the reported dataset and analysis procedure.
  - Selected expression changes in hypoxic endothelial experimental systems.
- **does not establish:**
  - Direct lineage-tracing proof that the inferred trajectory is an in vivo cell-fate conversion.
  - A causal molecular mechanism from RARRES2 or TC2N to PAH or EndMT.
  - An independently externally validated or prospective diagnostic test, or demonstrated detection of early disease.
  - A validated serum PETS assay: the score was derived from transcriptomic expression, so discussion of serum translation remains a hypothesis.
  - Clinical efficacy or safety of chemerin/CMKLR1-targeted therapy, or any PETS-guided treatment benefit.

### Complete reviewed limitations

- Human datasets are retrospective and the single-cell analysis has few donor samples; thousands of cells do not imply thousands of independent patients.
- Trajectory inference, pathway scoring, ligand-receptor inference and co-expression are computational associations, not direct causal mechanisms.
- The machine-learning testing subset is an internal split of GSE117261 and was also used to compare the nine algorithms and select the preferred model. Reported performance may therefore be optimistic. No untouched final test set, independent external clinical validation or prospective validation was established.
- PETS is based on transcript expression. Discussion of serum-marker applications should not be read as a validated blood test.
- Main text reports 602 EC3 marker genes, but the retrieved original Table S4 contains 604 distinct gene rows. This unresolved ancillary count difference is not silently harmonized.
- A Results sentence describes lower incoming and higher outgoing communications but labels the role change in the opposite direction; no sender/receiver direction claim is carried into this evidence page.
- A main-text sentence refers to MSRB1 while the candidate list and primer list use MSRB3. The page avoids drawing a gene-specific conclusion from that inconsistent sentence.
- Targeted expression experiments do not demonstrate a beneficial intervention. Experimental sample sizes and fold-change values are not invented from plots.

## Disulfidptosis-related expression clusters and inferred immune composition

### Exploring the diagnostic and immune infiltration roles of disulfidptosis related genes in pulmonary hypertension

**Authors:** Xin Tan; Ningning Zhang; Ge Zhang; Shuai Xu; Yiyao Zeng; Fenlan Bian; Bi Tang; Hongju Wang; Jili Fan; Xiaohong Bo; Yangjun Fu; Huimin Fan; Yafeng Zhou; Pinfang Kang

**Year:** 2024 · **Journal:** Respiratory Research · **Publication type:** Article

[Author evidence page](https://drgezhang.com/papers/doi-10-1186-s12931-024-02978-w.html) · [Formal publication DOI](https://doi.org/10.1186/s12931-024-02978-w) · [BibTeX](https://drgezhang.com/citations/doi-10-1186-s12931-024-02978-w.bib) · [RIS](https://drgezhang.com/citations/doi-10-1186-s12931-024-02978-w.ris) · [CSL JSON](https://drgezhang.com/citations/doi-10-1186-s12931-024-02978-w.csl.json)

### What do the two molecular clusters represent?

They are computational clusters of the 58 PH expression profiles: C1 n=48 and C2 n=10. NDUFS1, DSTN and TLN1 are higher in C1; SLC7A11, LRPPRC, SLC3A2 and IQGAP1 are higher in C2. The clusters describe expression heterogeneity within the dataset.

[Unchanged reviewed answer](https://drgezhang.com/papers/doi-10-1186-s12931-024-02978-w.html#qa-2)

- [KF2](https://drgezhang.com/papers/doi-10-1186-s12931-024-02978-w.html#kf2) — Methods Sec5/Sec8; Results Identification of PH disulfidptosis cluster (Sec19); Figure 3; Supplementary Material 1 Figures S1-S5 (actual images, S4 GO/S5 KEGG); PDF pp. 5-6.

### What immune and pathway evidence is available?

CIBERSORT estimates relative proportions of 22 immune-cell types. Figure S3 and Results show higher inferred proportions in C2 for follicular helper T cells (**), activated NK cells (*) and activated dendritic cells (**). The figure caption defines * P < 0.05 and ** P < 0.01. The actual S5 KEGG image contrasts metabolic pathways toward C2 with immune/signaling pathways toward C1; actual S4 contains GO terms. The article references those two figures in reverse order.

[Unchanged reviewed answer](https://drgezhang.com/papers/doi-10-1186-s12931-024-02978-w.html#qa-3)

- [KF2](https://drgezhang.com/papers/doi-10-1186-s12931-024-02978-w.html#kf2) — Methods Sec5/Sec8; Results Identification of PH disulfidptosis cluster (Sec19); Figure 3; Supplementary Material 1 Figures S1-S5 (actual images, S4 GO/S5 KEGG); PDF pp. 5-6.

### Reviewed study profile

- **profile type:**
  multicohort_omics
- **study design:**
  Retrospective public-expression analysis with candidate screening, consensus clustering, CIBERSORT, GSVA, SVM/RF/GLM/XGB comparisons, nomogram and additional dataset ROC analyses; predicted ceRNA/drug networks and docking; separate four-week hypoxic-rat experiment.
- **evidence type:**
  Bulk-expression association; published model-evaluation summaries; inferred immune/pathway patterns; computational networks/docking; animal lung histology, right ventricular pressure and Western blot.
- **population:**
  Article-reported PH/control expression samples and additional PH-related datasets; male SPF animals described principally as rats allocated to control or hypoxic pulmonary hypertension groups.
- **primary endpoint:**
  Prioritization and expression characterization of disulfidptosis-related candidates in PH.
- **secondary endpoint:**
  Molecular clusters, reported model/nomogram evaluations, relative immune patterns, GSVA, predicted ceRNA/drug relationships, and animal lung/pressure/protein readouts.
- **data modalities:**
  - Public bulk gene expression
  - Inferred relative immune-cell proportions
  - GSVA pathway/function scores
  - Computational ceRNA and drug-target networks
  - Molecular docking
  - Animal lung histology and protein
  - Animal right ventricular pressure
- **external validation:**
  true
- **scale metrics:**
  - - **label:**
      Methods discovery samples
    - **value:**
      GSE117261: 25 controls and 58 PH expression profiles
  - - **label:**
      Screening and prioritization
    - **value:**
      23 candidates; 12 differential genes; 5 prioritized genes
  - - **label:**
      PH clusters
    - **value:**
      Cluster 1: 48 profiles; Cluster 2: 10 profiles
  - - **label:**
      Additional dataset analyses
    - **value:**
      Figure 5D: GSE24988 PH; Figure 5E/F: GSE33463 idiopathic PAH/scleroderma-associated PAH; the supplied supplements contain the sample table heading only
  - - **label:**
      Animal allocation
    - **value:**
      Methods: control n=6 and HPH n=6; Figure 8C Western blot caption: n=3
  - - **label:**
      Hypoxia exposure
    - **value:**
      10% oxygen, 8 hours/day, 6 days/week for 4 weeks
- **counting note:**
  Expression profiles, inferred cell proportions and animal assay units are separate. The 25/58 discovery count is the Methods report; abstract accessions differ. Additional dataset group counts and unique-patient independence are not reconstructed. Animal allocation n=6/group and Western blot caption n=3 are retained separately; assay reuse and biological-versus-technical replication are not inferred. The article reports evaluation in additional datasets. Sample independence and transfer of a frozen model remain unclear.

### Complete reviewed evidence scope

- **supports:**
  - The article-reported expression differences and computational PH-profile clusters.
  - Published model estimates as source-specific summaries, including the discrepant labels and GLM value.
  - Predicted ceRNA/drug relationships, docking hypotheses and animal hypoxia-associated injury/protein directions.
- **does not establish:**
  - A fully specified, independently validated clinical PH test or prospective decision benefit.
  - A causal role for the five genes or direct demonstration of disulfidptosis from expression follow-up.
  - Experimental folic-acid binding, target engagement or treatment efficacy in this study.

### Complete reviewed limitations

- Dataset identity differs between abstract, Methods and ROC Results: the source-specific accession mapping is retained in KF1/KF4; additional dataset group counts and analytical independence are not reconstructed.
- Model task and partition wording differ between PH diagnosis, patient-cluster differentiation, training-data cross-validation and testing-cohort caption. Figure 4D gives GLM AUC 0.576 versus 0.756 in Results.
- CIBERSORT estimates relative immune proportions. Results reverses the references to S4 and S5. The supplement captions describe S4 as pathway activity and S5 as biological function, while the corresponding images contain GO terms and KEGG pathways, respectively.
- Animal allocation n=6/group and Western blot caption n=3 are different units. Assay reuse/replicate type are incompletely described, and one allocation sentence switches species terminology.
- Expression follow-up and predicted ceRNA/drug networks supply hypotheses; candidate perturbation, direct disulfidptosis assays and folic-acid treatment effects were not tested.
