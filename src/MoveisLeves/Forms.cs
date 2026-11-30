using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Windows.Forms;

namespace MoveisLeves
{
    /// <summary>First dialog: input file, detail level, where to save the .rfa.</summary>
    public class OptionsForm : Form
    {
        readonly TextBox _file = new TextBox { Width = 360 };
        readonly TextBox _folder = new TextBox { Width = 360 };
        readonly TextBox _blender = new TextBox { Width = 360 };
        readonly RadioButton _r3 = new RadioButton { Text = "Leve — 3.000 faces (recomendado)", AutoSize = true };
        readonly RadioButton _r6 = new RadioButton { Text = "Médio — 6.000 faces", AutoSize = true };
        readonly RadioButton _r12 = new RadioButton { Text = "Detalhado — 12.000 faces", AutoSize = true };
        readonly Settings _s;

        public string InputFile => _file.Text.Trim();

        public OptionsForm(Settings s, bool intoFamily)
        {
            _s = s;
            Text = "Móveis Leves — importar móvel simplificado";
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = MinimizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            AutoSize = true;
            AutoSizeMode = AutoSizeMode.GrowAndShrink;
            Padding = new Padding(12);
            Font = new Font("Segoe UI", 9f);

            var t = new TableLayoutPanel { ColumnCount = 3, AutoSize = true, Dock = DockStyle.Fill };
            t.Controls.Add(new Label { Text = "Arquivo do modelo (.zip, .dae ou .obj):", AutoSize = true }, 0, 0);
            t.SetColumnSpan(t.GetControlFromPosition(0, 0), 3);
            t.Controls.Add(_file, 0, 1);
            t.SetColumnSpan(_file, 2);
            var bFile = new Button { Text = "Procurar…", AutoSize = true };
            bFile.Click += (a, b) => PickFile();
            t.Controls.Add(bFile, 2, 1);

            var grp = new GroupBox { Text = "Nível de detalhe", AutoSize = true, Dock = DockStyle.Fill };
            var flow = new FlowLayoutPanel { FlowDirection = FlowDirection.TopDown, AutoSize = true, Dock = DockStyle.Fill };
            flow.Controls.AddRange(new Control[] { _r3, _r6, _r12 });
            grp.Controls.Add(flow);
            t.Controls.Add(grp, 0, 2);
            t.SetColumnSpan(grp, 3);
            (s.Faces >= 12000 ? _r12 : s.Faces >= 6000 ? _r6 : _r3).Checked = true;

            int row = 3;
            if (!intoFamily)
            {
                t.Controls.Add(new Label { Text = "Salvar as famílias (.rfa) em:", AutoSize = true }, 0, row);
                t.SetColumnSpan(t.GetControlFromPosition(0, row), 3);
                row++;
                _folder.Text = s.FamilyFolder;
                t.Controls.Add(_folder, 0, row);
                t.SetColumnSpan(_folder, 2);
                var bF = new Button { Text = "Procurar…", AutoSize = true };
                bF.Click += (a, b) =>
                {
                    using var d = new FolderBrowserDialog { SelectedPath = _folder.Text };
                    if (d.ShowDialog(this) == DialogResult.OK) _folder.Text = d.SelectedPath;
                };
                t.Controls.Add(bF, 2, row);
                row++;
            }

            t.Controls.Add(new Label { Text = "Blender (blender.exe):", AutoSize = true }, 0, row);
            t.SetColumnSpan(t.GetControlFromPosition(0, row), 3);
            row++;
            _blender.Text = s.BlenderPath;
            t.Controls.Add(_blender, 0, row);
            t.SetColumnSpan(_blender, 2);
            var bB = new Button { Text = "Procurar…", AutoSize = true };
            bB.Click += (a, b) =>
            {
                using var d = new OpenFileDialog { Filter = "blender.exe|blender.exe", Title = "Localize o blender.exe" };
                if (d.ShowDialog(this) == DialogResult.OK) _blender.Text = d.FileName;
            };
            t.Controls.Add(bB, 2, row);
            row++;

            var ok = new Button { Text = "Importar", AutoSize = true, DialogResult = DialogResult.None };
            var cancel = new Button { Text = "Cancelar", AutoSize = true, DialogResult = DialogResult.Cancel };
            ok.Click += (a, b) => Confirm();
            var buttons = new FlowLayoutPanel { FlowDirection = FlowDirection.RightToLeft, AutoSize = true, Dock = DockStyle.Fill };
            buttons.Controls.Add(cancel);
            buttons.Controls.Add(ok);
            t.Controls.Add(buttons, 0, row);
            t.SetColumnSpan(buttons, 3);
            AcceptButton = ok;
            CancelButton = cancel;
            Controls.Add(t);
        }

        void PickFile()
        {
            using var d = new OpenFileDialog
            {
                Title = "Escolha o modelo baixado do 3D Warehouse",
                Filter = "Modelos 3D (*.zip;*.dae;*.obj)|*.zip;*.dae;*.obj|Todos os arquivos|*.*",
                InitialDirectory = Directory.Exists(_s.LastInputFolder) ? _s.LastInputFolder
                    : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Downloads"),
            };
            if (d.ShowDialog(this) == DialogResult.OK) _file.Text = d.FileName;
        }

        void Confirm()
        {
            string ext = Path.GetExtension(InputFile).ToLowerInvariant();
            if (!File.Exists(InputFile) || (ext != ".zip" && ext != ".dae" && ext != ".obj"))
            {
                MessageBox.Show(this, ext == ".skp"
                    ? "Arquivos .skp não podem ser simplificados.\nNo 3D Warehouse, baixe o modelo na opção \"Collada (.dae)\"."
                    : "Escolha um arquivo .zip, .dae ou .obj.", Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }
            if (!File.Exists(_blender.Text.Trim()))
            {
                MessageBox.Show(this, "Não encontrei o Blender. Instale pelo site blender.org ou indique o blender.exe.",
                    Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }
            _s.Faces = _r12.Checked ? 12000 : _r6.Checked ? 6000 : 3000;
            _s.BlenderPath = _blender.Text.Trim();
            if (_folder.Text.Trim().Length > 0) _s.FamilyFolder = _folder.Text.Trim();
            _s.LastInputFolder = Path.GetDirectoryName(InputFile);
            DialogResult = DialogResult.OK;
            Close();
        }
    }

    /// <summary>Small "working…" window shown while Blender runs.</summary>
    public class ProgressForm : Form
    {
        readonly Label _label = new Label { AutoSize = true, MaximumSize = new Size(420, 0) };
        public ProgressForm()
        {
            Text = "Móveis Leves";
            FormBorderStyle = FormBorderStyle.FixedDialog;
            ControlBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            ShowInTaskbar = false;
            TopMost = true;
            AutoSize = true;
            AutoSizeMode = AutoSizeMode.GrowAndShrink;
            Padding = new Padding(14);
            Font = new Font("Segoe UI", 9f);
            var flow = new FlowLayoutPanel { FlowDirection = FlowDirection.TopDown, AutoSize = true };
            flow.Controls.Add(_label);
            flow.Controls.Add(new ProgressBar { Style = ProgressBarStyle.Marquee, Width = 420, Height = 16 });
            Controls.Add(flow);
        }
        public void SetText(string s) { _label.Text = s; Application.DoEvents(); }
    }

    /// <summary>Lets the user tick which pieces of a multi-piece file to import.</summary>
    public class PiecePickerForm : Form
    {
        readonly ListView _list = new ListView { View = View.LargeIcon, CheckBoxes = true, Width = 760, Height = 420 };
        readonly List<Piece> _pieces;
        public List<Piece> Selected { get; } = new List<Piece>();

        public PiecePickerForm(List<Piece> pieces)
        {
            _pieces = pieces;
            Text = "Este arquivo tem " + pieces.Count + " peças — marque quais importar";
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = MinimizeBox = false;
            AutoSize = true;
            AutoSizeMode = AutoSizeMode.GrowAndShrink;
            Padding = new Padding(10);
            Font = new Font("Segoe UI", 9f);

            var images = new ImageList { ImageSize = new Size(210, 150), ColorDepth = ColorDepth.Depth32Bit };
            for (int i = 0; i < pieces.Count; i++)
            {
                try
                {
                    using var fs = new FileStream(pieces[i].Preview, FileMode.Open, FileAccess.Read);
                    images.Images.Add(Image.FromStream(fs));
                }
                catch { images.Images.Add(new Bitmap(210, 150)); }
                var p = pieces[i];
                _list.Items.Add(new ListViewItem(
                    $"Peça {p.Index}: {p.DimsCm[0]}×{p.DimsCm[1]}×{p.DimsCm[2]} cm", i) { Checked = pieces.Count <= 2 });
            }
            _list.LargeImageList = images;

            var ok = new Button { Text = "Importar marcadas", AutoSize = true };
            var cancel = new Button { Text = "Cancelar", AutoSize = true, DialogResult = DialogResult.Cancel };
            ok.Click += (a, b) =>
            {
                Selected.Clear();
                foreach (ListViewItem it in _list.Items)
                    if (it.Checked) Selected.Add(_pieces[it.ImageIndex]);
                if (Selected.Count == 0) { MessageBox.Show(this, "Marque pelo menos uma peça."); return; }
                DialogResult = DialogResult.OK;
                Close();
            };
            var buttons = new FlowLayoutPanel { FlowDirection = FlowDirection.RightToLeft, AutoSize = true, Dock = DockStyle.Bottom };
            buttons.Controls.Add(cancel);
            buttons.Controls.Add(ok);
            var flow = new FlowLayoutPanel { FlowDirection = FlowDirection.TopDown, AutoSize = true };
            flow.Controls.Add(_list);
            flow.Controls.Add(buttons);
            Controls.Add(flow);
            AcceptButton = ok;
            CancelButton = cancel;
        }
    }
}
