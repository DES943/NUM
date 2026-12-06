#ifndef GRAPH_LIST_FUNCTION_MODELS_CONTROLLER_H
#define GRAPH_LIST_FUNCTION_MODELS_CONTROLLER_H

#include <escher.h>
#include <apps/i18n.h>
#include <apps/shared/continuous_function.h>

namespace Graph {

class ListController;

/* NUM : fenêtre « Modèles » (bouton d'une fonction vide), affichée par-dessus
 * la liste comme dans Epsilon. Choisir un modèle remplace le type et
 * l'expression de la fonction. */
class FunctionModelsController : public ViewController, public ListViewDataSource, public SelectableTableViewDataSource {
public:
  FunctionModelsController(Responder * parentResponder, ListController * listController);
  void setRecord(Ion::Storage::Record record) { m_record = record; clearLayouts(); }
  // Affiche la fenêtre par-dessus l'application
  void present();
  const char * title() override;
  View * view() override { return &m_contentView; }
  void viewWillAppear() override;
  void viewDidDisappear() override;
  void didBecomeFirstResponder() override;
  bool handleEvent(Ion::Events::Event event) override;

  int numberOfRows() const override { return k_numberOfModels; }
  KDCoordinate rowHeight(int j) override;
  KDCoordinate cumulatedHeightFromIndex(int j) override;
  int indexFromCumulatedHeight(KDCoordinate offsetY) override;
  HighlightCell * reusableCell(int index, int type) override;
  int reusableCellCount(int type) override { return k_maxNumberOfDisplayedRows; }
  int typeAtLocation(int i, int j) override { return 0; }
  void willDisplayCellForIndex(HighlightCell * cell, int index) override;
private:
  struct Model {
    Shared::ContinuousFunction::PlotType plotType;
    const char * expression;
    I18n::Message caption;
  };
  // Bandeau de titre, puis la liste, dans un cadre
  class ContentView : public View {
  public:
    ContentView(SelectableTableView * table) : m_table(table) {}
    void drawRect(KDContext * ctx, KDRect rect) const override;
    static constexpr KDCoordinate k_titleHeight = 20;
  private:
    int numberOfSubviews() const override { return 1; }
    View * subviewAtIndex(int index) override { return m_table; }
    void layoutSubviews(bool force = false) override;
    SelectableTableView * m_table;
  };
  constexpr static int k_numberOfModels = 9;
  constexpr static int k_maxNumberOfDisplayedRows = 6;
  static const Model k_models[k_numberOfModels];
  void dismiss();
  Poincare::Layout layoutForModel(int index);
  void computeRowHeights();
  void clearLayouts();
  SelectableTableView m_selectableTableView;
  ContentView m_contentView;
  ExpressionTableCellWithPointer m_cells[k_maxNumberOfDisplayedRows];
  ListController * m_listController;
  Ion::Storage::Record m_record;
  /* Hauteurs des lignes, calculées une fois : la liste les demande à chaque
   * défilement, et chacune demande d'analyser et de mettre en page une
   * expression. 0 = pas encore calculées. */
  KDCoordinate m_rowHeights[k_numberOfModels];
  KDCoordinate m_cumulatedHeights[k_numberOfModels + 1];
  /* Mises en page des modèles, gardées pendant que la fenêtre est ouverte
   * (libérées à la fermeture pour rendre la place au pool de Poincaré). */
  Poincare::Layout m_layouts[k_numberOfModels];
};

}

#endif
