import queue

from palmmicrostock import IbkrStock, PalmmicroStock 

class GridTrading:
	CURR_FUT = '202703'
	NEXT_FUT = '202706'

	def __init__(self, bRunning):
		self.bRunning = bRunning
		self.arOrder = {}
		self.spx_cal = {}
		if self.bRunning:
			self.arOrder['KWEB'] = self._getOrderArray([18.64, 19.74, 21.06, 21.83, 22.01, 22.15, 22.59, 23.94, 28.13, 30.39, 42.14], 200, 2, -1)
			self.arOrder['TLT'] = self._getOrderArray([76.70, 78.74, 80.02, 80.51, 80.79, 82.28, 83.05, 87.79], 100, 1, -1)
			self.arOrder['SPX'] = self._getOrderArray([5771.31, 6870.49, 7162.43, 7231.41, 7336.75, 7592.34, 8104.65, 8178.86])
			self._adjustOrderArray('MES' + self.CURR_FUT, self.arOrder['SPX'], 1.0083, 2, 4)
			self._adjustOrderArray('MES' + self.NEXT_FUT, self.arOrder['SPX'], 1.0194, -1, -1)
            
	@staticmethod
	def _getOrderArray(arPrice = [], iSize = 1, iBuyPos = -1, iSellPos = -1, iAvgPos = -1):
		iLen = len(arPrice)
		if iSellPos >= iLen or iSellPos < -1:
			iSellPos = -1
		if iBuyPos  >= iLen or iBuyPos < -1:
			iBuyPos = -1
		ar = {'price': arPrice,
			  'BUY_id': -1,
			  'SELL_id': -1,
			  'BUY_pos': iBuyPos,
			  'SELL_pos': iSellPos,
			  'BUY_org_pos': iBuyPos,
			  'SELL_org_pos': iSellPos,
			  'VWAP_pos': iAvgPos,
			  'size': iSize
			 }
		return ar

	@staticmethod
	def _adjustPriceArray(arPrice, fAdjust):
		arNew = []
		for fPrice in arPrice:
			arNew.append(round(round(4.0 * fPrice * fAdjust) / 4.0, 2))
		return arNew

	def _adjustOrderArray(self, strSymbol, arOrder, fAdjust, iBuyPos = -1, iSellPos = -1):
		self.arOrder[strSymbol] = self._getOrderArray(self._adjustPriceArray(arOrder['price'], fAdjust), arOrder['size'], iBuyPos, iSellPos)
		self.spx_cal[strSymbol] = Calibration(strSymbol)

	def GetSymbolArray(self):
		return self.arOrder.keys()

	def Run(self):
		if self.bRunning:
			self._runOrderChanged()
			for stock in IbkrStock.GetGridStocks().values():
				for strType in stock.GetTypeList():
					bUpdated = False
					with PalmmicroStock._global_lock:
						if stock.IsUpdated(strType):
							(strSymbol, fPrice), = stock.GetNamePrice(strType).items()
							stock.SetUpdated(strType, False)
							bUpdated = True
					if bUpdated:		
						arOrder = self.arOrder[strSymbol]
						iSize = arOrder['size']
						arPrice = arOrder['price']
						if strType == 'BUY':
							self._bidPriceTrade(strSymbol, fPrice, arOrder, iSize, arPrice)
						else:
							self._askPriceTrade(strSymbol, fPrice, arOrder, iSize, arPrice)
				if PalmmicroStock.IsMarketOpen():
					bUpdated = False
					with PalmmicroStock._global_lock:
						if stock.IsUpdated('LAST'):
							(strSymbol, fPrice), = stock.GetNamePrice('LAST').items()
							stock.SetUpdated('LAST', False)
							bUpdated = True
					if bUpdated:		
						self._lastPriceTrade(strSymbol, fPrice)

	def _placeOrder(self, strSymbol, fPrice, iSize, strAction, iOrderId = -1):
		if strSymbol in self.arOrder:
			if iOrderId == -1:
				print(f'新{strAction} {strSymbol}订单')
			else:
				print(f'修改{strAction} {strSymbol}订单: orderId={iOrderId}')
			return IbkrStock.PlaceOrder(strSymbol, fPrice, iSize, strAction, iOrderId)
		return -1

	def _askPriceTrade(self, strSymbol, fSell, arOrder, iSize, arPrice):
		iPos = arOrder['BUY_org_pos']
		if iPos != -1:
			fPrice = arPrice[iPos]
			if arOrder['BUY_id'] == -1:
				if fSell > fPrice:
					arOrder['BUY_id'] = self._placeOrder(strSymbol, fPrice, iSize, 'BUY')
				elif iPos >= 1:
					iActPos = iPos - 1
					if fSell > arPrice[iActPos]:
						arOrder['BUY_id'] = self._placeOrder(strSymbol, arPrice[iActPos], iSize, 'BUY')
						arOrder['BUY_pos'] = iActPos
			elif iPos != arOrder['BUY_pos']:
				if fSell > fPrice:
					self._placeOrder(strSymbol, fPrice, iSize, 'BUY', arOrder['BUY_id'])
					arOrder['BUY_pos'] = iPos

	def _bidPriceTrade(self, strSymbol, fBuy, arOrder, iSize, arPrice):
		iPos = arOrder['SELL_org_pos']
		if iPos != -1:
			fPrice = arPrice[iPos]
			if arOrder['SELL_id'] == -1:
				if fBuy < fPrice:
					arOrder['SELL_id'] = self._placeOrder(strSymbol, fPrice, iSize, 'SELL')
				elif iPos < len(arPrice) - 1:
					iActPos = iPos + 1
					if fBuy < arPrice[iActPos]:
						arOrder['SELL_id'] = self._placeOrder(strSymbol, arPrice[iActPos], iSize, 'SELL')
						arOrder['SELL_pos'] = iActPos
			elif iPos != arOrder['SELL_pos']:
				if fBuy < fPrice:
					self._placeOrder(strSymbol, fPrice, iSize, 'SELL', arOrder['SELL_id'])
					arOrder['SELL_pos'] = iPos

	def __get_buy_symbol(self, strSymbol):
		if strSymbol.startswith('MES'):
			#return 'MES' + self.NEXT_FUT
			return 'MES' + self.CURR_FUT
		else:
			return strSymbol

	def __get_sell_symbol(self, strSymbol):
		if strSymbol.startswith('MES'):
			#return 'MES' + self.NEXT_FUT
			return 'MES' + self.CURR_FUT
		else:
			return strSymbol

	def _lastPriceTrade(self, strSymbol, fLast):
		if strSymbol.startswith('MES'):
			fAdjust = self.spx_cal[strSymbol].Calc(fLast)
			if fAdjust > 1.0:
				arOrder = self.arOrder[strSymbol]
				arNew = self._adjustPriceArray(self.arOrder['SPX']['price'], fAdjust)
				for iIndex in range(len(arNew)):
					fNew = arNew[iIndex]
					if abs(fNew - arOrder['price'][iIndex]) > 0.01:
						arOrder['price'][iIndex] = fNew
						if strSymbol == self.__get_buy_symbol(strSymbol):
							if arOrder['BUY_id'] != -1 and arOrder['BUY_pos'] == iIndex:
								self._placeOrder(strSymbol, fNew, arOrder['size'], 'BUY', arOrder['BUY_id'])
						if strSymbol == self.__get_sell_symbol(strSymbol):
							if arOrder['SELL_id'] != -1 and arOrder['SELL_pos'] == iIndex:
								self._placeOrder(strSymbol, fNew, arOrder['size'], 'SELL', arOrder['SELL_id'])
				print(arOrder)
		elif strSymbol == 'SPX':
			for key in self.spx_cal:
				self.spx_cal[key].SetPrice(fLast)

	@staticmethod
	def IncSellPos(arOrder, iFrom):
		arOrder['SELL_pos'] = iFrom + 1
		if arOrder['SELL_pos'] >= len(arOrder['price']):
			arOrder['SELL_pos'] = -1

	def _handle_filled(self, filled):
		# 处理成交订单
		orderId = filled['orderId']
		for strSymbol in self.arOrder.keys():
			arOrder = self.arOrder[strSymbol]
			if arOrder['BUY_id'] == orderId:
				if arOrder['size'] == int(filled['cumQty']):
					arOrder['BUY_id'] = -1
					strSellSymbol = self.__get_sell_symbol(strSymbol)
					arSellOrder = self.arOrder[strSellSymbol]
					iOldSellPos = arSellOrder['SELL_pos']
					self.IncSellPos(arSellOrder, arOrder['BUY_pos'])
					iSellPos = arSellOrder['SELL_pos']
					arSellOrder['SELL_org_pos'] = iSellPos
					arOrder['BUY_pos'] -= 1
					arOrder['BUY_org_pos'] = arOrder['BUY_pos']
					if arSellOrder['SELL_id'] != -1 and iSellPos > -1 and iSellPos != iOldSellPos:
						fPrice = arSellOrder['price'][iSellPos]
						#if arSellOrder['VWAP_pos'] == iSellPos:
						self._placeOrder(strSellSymbol, fPrice, arSellOrder['size'], 'SELL', arSellOrder['SELL_id'])
				return True
			elif arOrder['SELL_id'] == orderId:
				if arOrder['size'] == int(filled['cumQty']):
					arOrder['SELL_id'] = -1
					strBuySymbol = self.__get_buy_symbol(strSymbol)
					arBuyOrder = self.arOrder[strBuySymbol]
					iOldBuyPos = arBuyOrder['BUY_pos']
					arBuyOrder['BUY_pos'] = arOrder['SELL_pos'] - 1
					arBuyOrder['BUY_org_pos'] = arBuyOrder['BUY_pos']
					self.IncSellPos(arOrder, arOrder['SELL_pos'])
					arOrder['SELL_org_pos'] = arOrder['SELL_pos']
					if arBuyOrder['BUY_id'] != -1 and arBuyOrder['BUY_pos'] > -1 and arBuyOrder['BUY_pos'] != iOldBuyPos:
						self._placeOrder(strBuySymbol, arBuyOrder['price'][arBuyOrder['BUY_pos']], arBuyOrder['size'], 'BUY', arBuyOrder['BUY_id'])
				return True
		return False

	def _handle_cancelled(self, orderId):
		# 处理撤单订单
		print(f'订单撤单: orderId={orderId}')
		for strSymbol in self.arOrder.keys():
			arOrder = self.arOrder[strSymbol]
			if arOrder['BUY_id'] == orderId:
				arOrder['BUY_id'] = -1
				arOrder['BUY_pos'] = -1
				arOrder['BUY_org_pos'] = -1
				return True
			elif arOrder['SELL_id'] == orderId:
				arOrder['SELL_id'] = -1
				arOrder['SELL_pos'] = -1
				arOrder['SELL_org_pos'] = -1
				return True
		return False

	# 用 queue.Queue 后，get_nowait() 抛 queue.Empty 表示队列已空；
	# 每个 get() 成功后必须 task_done()，处理失败放回队尾前也要先 task_done()。
	def _runOrderChanged(self):
		filled_items = []
		cancelled_items = []
		filled_queue = IbkrStock.GetFilledQueue()
		cancelled_queue = IbkrStock.GetCancelledQueue()
		with IbkrStock.GetLock():
			# 一次性取出当前队列快照，避免处理失败的元素本轮被重复取出
			while True:
				try:
					filled_items.append(filled_queue.get_nowait())
					filled_queue.task_done()
				except queue.Empty:
					break
			while True:
				try:
					cancelled_items.append(cancelled_queue.get_nowait())
					cancelled_queue.task_done()
				except queue.Empty:
					break
		# 处理成交，处理不了的收集起来
		failed_filled = []
		for filled in filled_items:
			if not self._handle_filled(filled):
				failed_filled.append(filled)
		# 处理撤单，处理不了的收集起来
		failed_cancelled = []
		for cancelled_id in cancelled_items:
			if not self._handle_cancelled(cancelled_id):
				failed_cancelled.append(cancelled_id)
		# 把处理不了的放回队列（放队尾），留给其它消费者/下一轮
		# 注意：这些元素在上面的 get 时已经 task_done() 过了，这里 put 会重新计入 unfinished_tasks
		if failed_filled or failed_cancelled:
			with IbkrStock.GetLock():
				for filled in failed_filled:
					filled_queue.put(filled)
				for cancelled_id in failed_cancelled:
					cancelled_queue.put(cancelled_id)


class Calibration:
	def __init__(self, strDisplay):
		self.strDisplay = strDisplay
		self.fPrice = None
		self.Reset()

	def Reset(self):
		self.fTotal = 0.0
		self.iCount = 0

	def SetPrice(self, fPrice):
		self.fPrice = fPrice

	def Calc(self, fPeerPrice):
		if self.fPrice is not None:
			fRatio = fPeerPrice / self.fPrice
			self.fTotal += fRatio
			self.iCount += 1
			if self.iCount > 100:
				fAvg = round(self.fTotal / self.iCount, 4)
				print(self.strDisplay, 'last', round(fRatio, 4), 'avg', fAvg)
				self.Reset()
				return fAvg
		return 0.0
