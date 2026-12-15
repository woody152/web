import dtale
import pandas as pd
import threading
import time
import tkinter as tk
import winreg

from tkinter import ttk, PhotoImage, messagebox

from gridtrading import GridTrading
from palmmicrostock import PalmmicroStock, SinaStock, TdxStock, IbkrStock
from palmmicroapi import PalmmicroAPI, PalmmicroDataFrame
from palmmicrosocket import PalmmicroSocket
from telegrammsg import TelegramMsg

class PalmmicroApp:
	TIMEOUT = 4
	REG_PATH = r'Software\Palmmicro\auto'
	DEFAULT_GEOMETRY = '1024x768'
	# RenderMode: 0=不连接, 1=onrender公网, 2=腾讯云
	RENDER_URLS = {1: 'wss://palmmicro.onrender.com/ws',
				   2: 'ws://43.129.92.33:10000/ws',
				  }
	DEFAULT_RENDER_MODE = 0
	DEFAULT_TWS_PORT = 7497
	DEFAULT_TWS_ID = 2
	DEFAULT_US_GRID = False

	def __init__(self, root):
		self.root = root
		root.title('Palmmicro')
		self.running = True
		# 软件版本号
		self.version = '0.89'
		# 把DataFrame数据发送到公网，未避免重复发送，大家在运行前先看一下onrender.com和腾讯云上有没有数据在刷新。
		self.iRenderMode = self._load_render_mode()
		self.iTwsPort = self._load_tws_port()
		self.iTwsId = self._load_tws_id()
		self.bUsGrid = self._load_us_grid()
		# 初始化企业微信数据发送程序，跟本地部署无关，不用管它，也不要注释掉。
		self.tg = TelegramMsg()
		self.grid = GridTrading(self.bUsGrid)
		# 创建DataFrame
		self.df = self.create_dataframe()
		if self.df is not None:
			# 启动数据更新线程
			self.update_thread = threading.Thread(target = self.update_data_loop, daemon = True, name = f"{self.__class__.__name__}-{self.version}")
			self.update_thread.start()
			if self.iRenderMode > 0:
				self.sender = PalmmicroSocket(self.RENDER_URLS[self.iRenderMode], self.get_current_data)
				self.sender.start()
			# 绑定窗口关闭事件
			root.protocol('WM_DELETE_WINDOW', self.on_closing)
		# 创建UI
		self.setup_ui()
		icon = PhotoImage(file = 'redfox.png')
		root.geometry(self._load_geometry())  # 恢复上次保存的窗口大小
		root.resizable(True, True)
		root.iconphoto(True, icon)
		# 保持引用，防止被垃圾回收
		root.icon_image = icon

	# 从注册表读取窗口大小，失败或没有记录时返回默认值。
	def _load_geometry(self) -> str:
		try:
			with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.REG_PATH) as key:
				strGeometry, _ = winreg.QueryValueEx(key, 'Geometry')
				# 简单校验格式，防止脏数据导致 geometry 报错
				iW, iH = strGeometry.lower().split('x')
				if int(iW) > 100 and int(iH) > 100:
					return strGeometry
		except (FileNotFoundError, OSError, ValueError):
			...
		return self.DEFAULT_GEOMETRY

	# 把当前窗口大小写入注册表
	def _save_geometry(self):
		try:
			strGeometry = self.root.geometry()          # 形如 '1024x768+100+100'
			strSize = strGeometry.split('+')[0]         # 只保留 '1024x768'
			with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self.REG_PATH) as key:
				winreg.SetValueEx(key, 'Geometry', 0, winreg.REG_SZ, strSize)
		except OSError as e:
			TdxStock.TqDebug(f'保存窗口大小失败: {e}')

	def _load_render_mode(self) -> int:
		try:
			with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.REG_PATH) as key:
				iMode, _ = winreg.QueryValueEx(key, 'RenderMode')
				if int(iMode) in (0, 1, 2):
					return int(iMode)
		except (FileNotFoundError, OSError, ValueError):
			...
		return self.DEFAULT_RENDER_MODE

	def _save_render_mode(self, iMode: int):
		try:
			with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self.REG_PATH) as key:
				winreg.SetValueEx(key, 'RenderMode', 0, winreg.REG_DWORD, iMode)
		except OSError as e:
			TdxStock.TqDebug(f'保存连接模式失败: {e}')

	def _load_tws_port(self) -> int:
		try:
			with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.REG_PATH) as key:
				iPort, _ = winreg.QueryValueEx(key, 'TwsPort')
				if 1 <= int(iPort) <= 65535:
					return int(iPort)
		except (FileNotFoundError, OSError, ValueError):
			...
		return self.DEFAULT_TWS_PORT

	def _save_tws_port(self, iPort: int):
		try:
			with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self.REG_PATH) as key:
				winreg.SetValueEx(key, 'TwsPort', 0, winreg.REG_DWORD, iPort)
		except OSError as e:
			TdxStock.TqDebug(f'保存TWS端口失败: {e}')

	def _load_tws_id(self) -> int:
		try:
			with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.REG_PATH) as key:
				iId, _ = winreg.QueryValueEx(key, 'TwsId')
				if int(iId) >= 0:
					return int(iId)
		except (FileNotFoundError, OSError, ValueError):
			...
		return self.DEFAULT_TWS_ID

	def _save_tws_id(self, iId: int):
		try:
			with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self.REG_PATH) as key:
				winreg.SetValueEx(key, 'TwsId', 0, winreg.REG_DWORD, iId)
		except OSError as e:
			TdxStock.TqDebug(f'保存TWS Client ID失败: {e}')

	def _load_us_grid(self) -> bool:
		try:
			with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.REG_PATH) as key:
				iValue, _ = winreg.QueryValueEx(key, 'UsGrid')
				return bool(int(iValue))
		except (FileNotFoundError, OSError, ValueError):
			...
		return self.DEFAULT_US_GRID

	def _save_us_grid(self, bValue: bool):
		try:
			with winreg.CreateKey(winreg.HKEY_CURRENT_USER, self.REG_PATH) as key:
				winreg.SetValueEx(key, 'UsGrid', 0, winreg.REG_DWORD, int(bValue))
		except OSError as e:
			TdxStock.TqDebug(f'保存美股网格交易设置失败: {e}')

	# iRenderMode > 0的时候使用的回调函数 - 返回当前最新数据
	def get_current_data(self) -> pd.DataFrame | None:
		if (self.iRenderMode == 1 and self.IsChinaMarketOpen()) or self.iRenderMode == 2:
			return self.pdf.GetDisplayDataFrame()
		return None

	def _debug(self, strDebug: str):
		self.strError = strDebug
		TdxStock.TqDebug(strDebug)

	def _waitIbkrStock(self, arIbkrStock, arIbkrSymbol):
		iCount = 0
		while True:
			self.arMktList = list(arIbkrStock.values())
			arSymbol = {d.GetSymbol() for d in self.arMktList}
			if set(arIbkrSymbol).issubset(arSymbol):
				return True
			iCount += 1
			if iCount > self.TIMEOUT:
				return False
			time.sleep(1)

	def _waitSinaStock(self):
		arFutureSymbol = SinaStock.GetFutureSymbols()
		iCount = 0
		bFilled = False
		while True:
			if all(key in self.arSinaStock for key in arFutureSymbol):
				bFilled = True
				break
			iCount += 1
			if iCount > self.TIMEOUT:
				break
			time.sleep(1)
		if bFilled:	
			for strSymbol in arFutureSymbol:
				self.arMktList.append(self.arSinaStock[strSymbol])
		return bFilled

	@staticmethod
	def _getIbkrSymbolArray(arMapping):
		arSymbol = list(set(s for sublist in arMapping.values() for s in sublist))
		for strSymbol in SinaStock.GetFutureSymbols():
			if strSymbol in arSymbol:
				arSymbol.remove(strSymbol)
		TdxStock.TqDebug(','.join(arSymbol))
		return arSymbol

	def create_dataframe(self):
		self.arMktList = []
		self.arTdxStock = TdxStock.TqInit()
		if self.arTdxStock is None:
			self.strError = '没有找到通达信Python软件, 请先安装运行支持Python接口的64位通达信程序。'
			return None
		else:
			if len(self.arTdxStock) == 0:
				self._debug('没有找到通达信自定义板块PLMM, 请先在自定义板块设置中导入Palmmicro.EBK文件。')
				return None
		self.arSinaStock = SinaStock.TaskInit()
		try:
			from _mytoken import BOT_TOKEN	# type: ignore
			config_dict = PalmmicroAPI.FetchData(PalmmicroStock.JoinSymbols(self.arTdxStock), BOT_TOKEN)
			if config_dict is None:
				self._debug('连接PalmmicroAPI接口失败, 请重新运行程序。多次失败的话可以尝试换一个网络和IP地址后再连接。')
				return None
			else:
				if isinstance(config_dict, dict) == False:
					self._debug('没有正确获得PalmmicroAPI接口数据, 原因是: ' + config_dict)
					return None
		except (ImportError, AttributeError):
			# 模块不存在或没有 BOT_TOKEN 变量
			self._debug('没有找到PalmmicroAPI接口密钥, 请联系woody@palmmicro.com获取授权。')
			return None
		api = PalmmicroAPI(config_dict)
		arIbkrSymbol = self._getIbkrSymbolArray(api.GetMapping())
		arIbkrStock = IbkrStock.InitAPI(arIbkrSymbol, self.grid.GetSymbolArray(), self.iTwsPort, self.iTwsId)
		if self._waitIbkrStock(arIbkrStock, arIbkrSymbol) == False:
			self._debug(f'没有找到TWS数据, 请确认TWS已经运行, 并且TWS API已经在{self.iTwsPort}端口打开了监听。')
			return None		
		if self._waitSinaStock() == False:
			self._debug('没有找到新浪数据, 请确认网络通信正常。')
			return None
		self.pdf = PalmmicroDataFrame(api)
		df = self.pdf.GetDataFrame()
		self.d_column_formats = {'Percent': {'fmt': '0.00%'}, 'SymbolPrice': {'fmt': '0.000'}}
		self.d = dtale.show(df, host = '127.0.0.1', port = 40005, column_formats = self.d_column_formats, reaper_on = False)
		self.d.open_browser()
		return df

	# 点击版本号按钮：弹出连接模式选择对话框。
	def on_version_clicked(self):
		dialog = tk.Toplevel(self.root)
		dialog.title('系统设置')
		dialog.transient(self.root)
		dialog.grab_set()
		dialog.resizable(False, False)
		iVar = tk.IntVar(value = self.iRenderMode)
		# TWS 参数用字符串变量保存，方便校验后再转 int
		strPortVar = tk.StringVar(value = str(self.iTwsPort))
		strIdVar = tk.StringVar(value = str(self.iTwsId))
		bGridVar = tk.BooleanVar(value = self.bUsGrid)
		frame = ttk.Frame(dialog, padding = 15)
		frame.pack(fill = tk.BOTH, expand = True)
		# 公网数据发送方式
		render_frame = ttk.LabelFrame(frame, text = '公网数据发送方式', padding = 10)
		render_frame.pack(fill = tk.X, pady = (0, 0))
		arOptions = [(0, '不发送（不连接任何服务器）'),
					 (1, 'palmmicro.onrender.com 公网服务器'),
					 (2, '腾讯云测试服务器'),
					]
		for iValue, strText in arOptions:
			ttk.Radiobutton(render_frame, text = strText, variable = iVar, value = iValue).pack(anchor = 'w', pady = 2)
		# TWS 连接参数
		tws_frame = ttk.LabelFrame(frame, text = 'TWS API连接参数', padding = 10)
		tws_frame.pack(fill = tk.X, pady = (15, 0))
		ttk.Label(tws_frame, text = '端口:').grid(row = 0, column = 0, sticky = 'w', pady = 2)
		ttk.Entry(tws_frame, textvariable = strPortVar, width = 10).grid(row = 0, column = 1, sticky = 'w', padx = (10, 0), pady = 2)
		ttk.Label(tws_frame, text = '(默认 7497)').grid(row = 0, column = 2, sticky = 'w', padx = (10, 0), pady = 2)
		ttk.Label(tws_frame, text = 'Client ID:').grid(row = 1, column = 0, sticky = 'w', pady = 2)
		ttk.Entry(tws_frame, textvariable = strIdVar, width = 10).grid(row = 1, column = 1, sticky = 'w', padx = (10, 0), pady = 2)
		ttk.Label(tws_frame, text = '(默认 2)').grid(row = 1, column = 2, sticky = 'w', padx = (10, 0), pady = 2)
		# 交易
		trade_frame = ttk.LabelFrame(frame, text = '交易', padding = 10)
		trade_frame.pack(fill = tk.X, pady = (15, 0))
		ttk.Checkbutton(trade_frame, text = '美股网格交易', variable = bGridVar, onvalue = True, offvalue = False).pack(anchor = 'w', pady = 2)
		ttk.Label(frame, text = '修改后需重启程序生效。', foreground = 'gray').pack(anchor = 'w', pady = (10, 0))

		def _on_ok():
			# 校验 TWS 端口
			try:
				iPort = int(strPortVar.get().strip())
				if iPort < 1 or iPort > 65535:
					raise ValueError
			except ValueError:
				messagebox.showerror('错误', '端口必须是 1 到 65535 之间的整数。', parent = dialog)
				return
			# 校验 Client ID
			try:
				iId = int(strIdVar.get().strip())
				if iId < 0:
					raise ValueError
			except ValueError:
				messagebox.showerror('错误', 'Client ID 必须是非负整数。', parent = dialog)
				return
			iNewMode = iVar.get()
			bNewGrid = bGridVar.get()
			self._save_render_mode(iNewMode)
			self._save_tws_port(iPort)
			self._save_tws_id(iId)
			self._save_us_grid(bNewGrid)
			dialog.destroy()
			bChanged = (self.iRenderMode != iNewMode) or (self.iTwsPort != iPort) or (self.iTwsId != iId) or (self.bUsGrid != bNewGrid)
			if bChanged:
				self.iRenderMode = iNewMode
				self.iTwsPort = iPort
				self.iTwsId = iId
				self.bUsGrid = bNewGrid
				messagebox.showinfo('提示', '设置已保存，重启程序后生效。', parent = self.root)

		btn_frame = ttk.Frame(frame)
		btn_frame.pack(fill = tk.X, pady = (15, 0))
		ttk.Button(btn_frame, text = '确定', command = _on_ok).pack(side = tk.RIGHT)
		ttk.Button(btn_frame, text = '取消', command = dialog.destroy).pack(side = tk.RIGHT, padx = (0, 10))
		# 居中显示在父窗口上
		dialog.update_idletasks()
		iX = self.root.winfo_x() + (self.root.winfo_width() - dialog.winfo_width()) // 2
		iY = self.root.winfo_y() + (self.root.winfo_height() - dialog.winfo_height()) // 2
		dialog.geometry(f'+{iX}+{iY}')

	# 设置UI界面
	def setup_ui(self):
		# 主框架
		main_frame = ttk.Frame(self.root, padding = '10')
		main_frame.pack(fill = tk.BOTH, expand = True)
		# 标题和版本号
		header_frame = ttk.Frame(main_frame)
		header_frame.pack(fill = tk.X, pady = (0, 10))
		title_label = ttk.Label(header_frame, text = '企业微信消息本地化部署软件', font = ('Arial', 12, 'bold'))
		title_label.pack(side = tk.LEFT)
		self.version_button = ttk.Button(header_frame, text = f"版本: {self.version}", command = self.on_version_clicked)
		self.version_button.pack(side = tk.RIGHT)		
		# 先创建状态栏（在Treeview之前）
		strStatus = self.strError if self.df is None else '请在通达信TQ策略管理器中查看更多状态信息'
		self.status_label = ttk.Label(main_frame, text = strStatus, relief = tk.SUNKEN, anchor = tk.W)
		self.status_label.pack(fill = tk.X, pady = (10, 0), side = tk.BOTTOM)
		# 创建Treeview来显示DataFrame
		if self.df is not None:
			self.create_treeview(main_frame)
	
	# 创建Treeview显示DataFrame(带三重索引, 显示方式与print一致)
	def create_treeview(self, parent):
		# 创建容器
		tree_frame = ttk.Frame(parent)
		tree_frame.pack(fill = tk.BOTH, expand = True)
		# 添加滚动条
		v_scrollbar = ttk.Scrollbar(tree_frame, orient = tk.VERTICAL)
		h_scrollbar = ttk.Scrollbar(tree_frame, orient = tk.HORIZONTAL)
		# 定义列 - 与print(DataFrame)一致，不重复显示索引
		# 索引列只显示一次：Symbol, Hedge, Type 作为前3列
		#columns = ['Symbol', 'Hedge', 'Type', 'Time', 'Percent', 'SymbolSize', 'SymbolPrice', 'HedgeSize', 'HedgePrice', 'Note']
		df_reset = self.df.reset_index()	# type: ignore
		columns = df_reset.columns.to_list()
		# 列显示名称
		#display_names = ['代码', '对冲代码', '方向', '时间', '溢价', '数量', '价格', '对冲数量', '对冲价格', '补充内容']
		display_df = self.pdf.GetDisplayDataFrame()
		display_names = display_df.columns.to_list()
		display_names.remove('折价')
		# 列宽度设置
		col_widths = [70, 74, 36, 60, 60, 80, 80, 80, 80, 300]
		# 创建Treeview
		self.tree = ttk.Treeview(tree_frame, columns = columns, show = 'headings', yscrollcommand = v_scrollbar.set, xscrollcommand = h_scrollbar.set, height = 15)
		# 配置滚动条
		v_scrollbar.config(command = self.tree.yview)
		h_scrollbar.config(command = self.tree.xview)
		# 设置列标题和宽度，所有列左对齐
		for col, name, width in zip(columns, display_names, col_widths):
			self.tree.heading(col, text = name, anchor = 'w')
			self.tree.column(col, width = width, anchor = 'w', stretch = False)
		# 布局
		self.tree.grid(row = 0, column = 0, sticky = 'nsew')
		v_scrollbar.grid(row = 0, column = 1, sticky = 'ns')
		h_scrollbar.grid(row = 1, column = 0, sticky = 'ew')
		tree_frame.grid_rowconfigure(0, weight = 1)
		tree_frame.grid_columnconfigure(0, weight = 1)
		# 初始化显示数据
		self.refresh_treeview()
	
	# 刷新Treeview显示(保留三重索引, 与print一致)
	def refresh_treeview(self):
		# 清空现有数据
		for item in self.tree.get_children():
			self.tree.delete(item)
		filtered_df = self.pdf.GetDisplayDataFrame()
		for row_num, (index, row) in enumerate(filtered_df.iterrows()):			
			item_id = self.tree.insert('', tk.END, values = (row.iloc[0], row.iloc[1], row.iloc[2], row.iloc[3], row.iloc[4], row.iloc[6], row.iloc[7], row.iloc[8], row.iloc[9], row.iloc[10]))
			# 如果Percent为负数，设置该行为红色
			if row.iloc[5]:
				self.tree.tag_configure('red', foreground = 'red')
				self.tree.item(item_id, tags = ('red',))
		# 更新状态
		if hasattr(self, 'status_label'):
			filtered_count = len(filtered_df)
			total_count = len(self.df)	# type: ignore
			self.status_label.config(text = f"显示行数: {filtered_count} (共{total_count}行，过滤{total_count - filtered_count}行)")
	
	# 数据更新循环 - 每0.1秒更新一次
	def update_data_loop(self):
		while self.running:
			if self.update_data():
				# 在主线程中刷新UI
				self.root.after(0, self.refresh_treeview)
				self.d.data = self.pdf.GetDataFrame()
				self.d.update_settings(column_formats = self.d_column_formats)
			time.sleep(0.1)

	def update_data(self):
		with PalmmicroStock._global_lock:
			self.grid.Run()
			bChanged = False
			for stock in self.arTdxStock.values():	# type: ignore
				for strType in stock.GetTypeList():
					strMktType = stock.GetPeerType(strType)
					for mkt_stock in self.arMktList:
						if stock.IsUpdated(strType) or mkt_stock.IsUpdated(strMktType):
							if self.pdf.ProcessPriceAndSize(stock, mkt_stock, strType, self.arSinaStock.get('CNY'), self.arMktList):
								bChanged = True
								if self.tg.IsRunning() and self.IsChinaMarketOpen():
								#if self.tg.IsRunning():
									self.tg.UpdateData(self.pdf, stock, mkt_stock, strType, strMktType)
					stock.SetUpdated(strType, False)
			for strMktType in PalmmicroStock.GetTypeList():
				for mkt_stock in self.arMktList:
					mkt_stock.SetUpdated(strMktType, False)
			return bChanged
	
	# 窗口关闭时的回调函数 - 释放资源
	def on_closing(self):
		TdxStock.TqDebug('正在关闭PalmmicroApp...')
		self._save_geometry()	# 保存窗口大小
		# 停止更新线程
		self.running = False
		if self.update_thread.is_alive():
			self.update_thread.join(timeout = 1)
		# 释放资源
		self.cleanup_resources()
		# 关闭窗口
		self.root.destroy()
	
	def cleanup_resources(self):
		# 在这里可以添加需要释放的资源例如：关闭数据库连接、保存配置文件、释放大对象等
		TdxStock.TqDebug('释放资源...')
		if hasattr(self, 'sender'):
			self.sender.stop()
		IbkrStock.FreeAPI()
		SinaStock.TaskFree()
		#TdxStock.TqFree()
		# 清理DataFrame
		if hasattr(self, 'df'):
			del self.df
		# 清理Treeview
		if hasattr(self, 'tree'):
			for item in self.tree.get_children():
				self.tree.delete(item)

	@staticmethod
	def IsChinaMarketOpen():
		iTime = PalmmicroStock.GetExchangeTime('SZSE')
		if iTime >= 915 and iTime < 1130:
			return True
		elif iTime >= 1300 and iTime < 1500:
			return True
		return False
